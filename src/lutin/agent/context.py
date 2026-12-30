"""The context window: how much room the request, the history and the progress sheet may take, the estimate of a
conversation's size, the gauge shown on the page, and the trimming of a request that would not fit."""

from .. import produced_files
from .. import progress_sheet
from .. import prompt_layout
from ..i18n import t as _t
import json
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from . import room
from .prompts import system_instructions
from .tool_calls import mode_tools, removed_result_line
from .. import app_context as _context

# Part of the window the request may take (adjust_context trims beyond it); the rest is room for the answer.
REQUEST_SHARE = 0.68
# Mark of a message Lutin adds at a step ("You have enough information..."): never taken for the question to keep,
# and removed before sending.
ADDED = "consigne_ajoutee"
# How far the request may go when the system message and the tools leave the history less than its floor (a quarter
# of the window).
MAX_SHARE = 0.85


def history_room(conv, r, tools=None):
    """Room the request leaves to the conversation messages, in tokens (ADR 0018).

    It is the share of the window that adjust_context keeps, minus the tools actually sent and the system message.
    The thresholds of the pruning and of the reminder are set on this figure: on an 8,192-token window the tool
    schemas take nearly half of it, and the request was trimmed long before the start came out (the start of the
    request changed with every answer, so the engine cache was useless). Never less than a quarter of the window:
    below that, every answer would need a pruning.
    """
    tools = mode_tools(r) if tools is None else tools
    taken = (
        len(json.dumps(tools, ensure_ascii=False))
        + len(system_instructions(r) + produced_files.instruction_folder(conv))
    ) // 3
    return max(int(r["num_ctx"] * REQUEST_SHARE) - taken, r["num_ctx"] // 4)


# The progress sheet starts when the history reaches this share of the pruning threshold (ADR 0019).
SHEET_START_SHARE = 0.5
# The threshold of summaries.prune, kept here because active_sheet reads it too (and summaries imports this module).
# Share of the window the messages may take before pruning (or what the request leaves them once the sheet is
# counted, if that is less).
PRUNE_THRESHOLD = 0.45


def active_sheet(conv, r, room=None):
    """True when the progress sheet keeps the thread of this conversation (ADR 0019).

    That is the case with a mission, a sheet already filled in (by the scribe, the model or the user), a start already
    removed or summarised, or a history halfway to the pruning threshold. Below that the conversation is short: the
    model sees everything, the sheet would only repeat the latest requests, its tool would take 240 tokens, and the
    scribe would cost a model call every third exchange for nothing. Halfway, the scribe has time to read the start
    before the pruning needs it.

    room: the result of history_room, if already computed.
    """
    if r.get("_mission") or conv.get("depart") or conv.get("resume"):
        return True
    try:
        if conv.get("id") and any(progress_sheet.read(conv["id"]).values()):
            return True
    except ValueError:
        pass
    msgs = conv.get("messages") or []
    if not msgs:
        return False
    room = history_room(conv, r) if room is None else room
    return estimate(msgs) >= int(min(int(r["num_ctx"] * PRUNE_THRESHOLD), room) * SHEET_START_SHARE)


# What a stored message carries for Lutin or for the page: the model never receives it, and it takes no room.
NOT_SENT = (
    "epingle",  # the marking is ours
    "ts",  # the timestamp serves the page
    "reflexion",  # the thinking recorded for display; what goes back to the model is `THOUGHT`
    "medias",
    "medias_fichiers",
    "fichiers_joints",
    "alerte_secret",  # the line shown to the person about a secret: the model gets its own instruction (ADR 0037)
    "sent_to",  # where an answer was produced
    "unfinished",  # whether it was stopped before its end: the page says it, the text shows it
    "versions",  # the other versions of a request (lutin.answer_versions)
    "edited",
    "said_by_lutin",  # what Lutin said of a problem, for the person (lutin.lutin_guide)
    "tour",  # the turn that changed files after this request (lutin.rewind)
)
# What a model thought at a step of the turn that is going on, given back to it with the calls it made: the models that
# think between two tools are trained so (their templates read it), and without it they begin again at every step, make
# the same edit twice and go round in circles. Those of the earlier turns are sent only to the models whose makers ask for
# them (`model_advice.Advice.keeps_thoughts`): Gemma and gpt-oss ask for the opposite.
THOUGHT = "thinking"
THOUGHT_MAX = 6000  # characters of one step; the end of a reflection says what was decided


def with_thoughts(messages, every_turn=False):
    """The same messages; those the model wrote since the last question carry what it thought then.

    `every_turn`: those of the earlier questions too, for the models whose makers ask for it (`model_advice`)."""
    last = max((i for i, m in enumerate(messages) if m.get("role") == "user" and not m.get(ADDED)), default=-1)
    if every_turn:
        return [
            dict(m, **{THOUGHT: str(m["reflexion"])[-THOUGHT_MAX:]})
            if m.get("role") == "assistant" and m.get("reflexion")
            else m
            for m in messages
        ]
    return [
        dict(m, **{THOUGHT: str(m["reflexion"])[-THOUGHT_MAX:]})
        if i > last and m.get("role") == "assistant" and m.get("tool_calls") and m.get("reflexion")
        else m
        for i, m in enumerate(messages)
    ]


def estimate(messages):
    """Estimate the size of messages in tokens (about three characters a token, 800 tokens an image)."""
    return (
        sum(len(json.dumps({k: v for k, v in m.items() if k not in NOT_SENT}, ensure_ascii=False)) for m in messages)
        + 2400 * sum(len(m.get("images") or ()) for m in messages)
    ) // 3


def compute_speed(stats):
    """Speeds from the figures Ollama gives at the end of an answer.

    Tokens/s written, tokens/s read, model load time. None if the answer is too short for the measure to mean anything.
    """
    written, read = int(stats.get("eval_count") or 0), int(stats.get("prompt_eval_count") or 0)
    write_seconds, read_seconds = (
        (stats.get("eval_duration") or 0) / 1e9,
        (stats.get("prompt_eval_duration") or 0) / 1e9,
    )
    if written < 5 or write_seconds <= 0:
        return None
    # The reading time only covers what the engine read: the tokens taken from its cache are not in it (2.1). Cut them
    # from the count, unless the count already leaves them out (llama.cpp's `prompt_n`, when there is no `usage`).
    cached = int(stats.get("prompt_cached_count") or 0)
    if 0 < cached <= read and not stats.get("prompt_count_without_cached"):
        read -= cached
    speed = {
        "ecriture": round(written / write_seconds, 1),
        "lecture": round(read / read_seconds) if read_seconds > 0 and read >= 50 else None,
        "chargement": round((stats.get("load_duration") or 0) / 1e9, 1),
        "total": round((stats.get("total_duration") or 0) / 1e9, 1),
        "jetons": written,
    }
    if "prompt_cached_count" in stats:
        # Tokens of the request taken from the engine's cache (2.1): only when the engine says so (not Ollama).
        speed["repris"] = int(stats["prompt_cached_count"])
    return speed


# Tokens: below this a window is not worth fitting a conversation to.
WINDOW_FLOOR = 1024


def trained_window(r):
    """The context length the Ollama model was trained for (`ctx_max` of its /api/show), or None when it is not known.

    Only for Ollama: the infos are read from Ollama's /api/show, and another engine may have a model of the same name.
    """
    if getattr(agent.current_engine(r), "kind", "") != "ollama":
        return None
    from .. import model_info

    found = (model_info.already_known(r["modele"], _m.DATA) or {}).get("ctx_max")
    return found if isinstance(found, int) and not isinstance(found, bool) and found > 0 else None


def measured_window(r):
    """How far this model was measured to follow on this machine (`lutin.model_limits`), or None. A model of a paired
    machine may have the same name on the same engine: its measures are its own."""
    from .. import model_limits

    return None if r.get("machine") else model_limits.window_of(agent.current_engine(r).id, r["modele"])


def effective_window(r, measured=True):
    """(window, source): the smallest of the setting, what the engine says it gives, what the model was trained for and
    how far it was measured to follow.

    source is "" when the setting stands, "moteur", "modele" or "mesure" when one of the others is smaller. Never raises: what
    cannot be asked does not bound the window. `measured=False`: without what was measured, to measure it again.
    """
    window, source = int(r["num_ctx"]), ""
    for name, ask in (
        ("moteur", lambda: getattr(agent.current_engine(r), "window_limit", lambda model: None)(r["modele"])),
        ("modele", lambda: trained_window(r)),
        ("mesure", lambda: measured_window(r) if measured else None),
    ):
        try:
            limit = ask()
        except Exception:  # noqa: BLE001  (the question must never prevent answering)
            continue
        if isinstance(limit, int) and not isinstance(limit, bool) and 0 < limit < window:
            window, source = max(WINDOW_FLOOR, limit), name
    return window, source


def fit_window(r, emit, conv_id):
    """Fit `r` to the window the model it names really has: the smallest of the setting, the engine's limit and the
    model's trained length (`effective_window`). True when the window is smaller than the setting.

    The setting stays in `r["_num_ctx_asked"]`: a turn that changes model (the router, the vision fallback, a recovery
    or a fallback) fits again from the setting, not from the window of the model it left, so a bigger model gets its
    room back. The person is told once per conversation and per figure, with the way to a larger window.
    """
    if not r.get("num_ctx"):
        return False
    asked = r.setdefault("_num_ctx_asked", int(r["num_ctx"]))
    # the longer window belongs to one model: another one that takes its place starts from the setting (`agent/room.py`)
    r["num_ctx"] = asked = room.wanted(r, asked)
    window, source = effective_window(r)
    if not source:
        return False
    r["num_ctx"] = window
    if TOLD["fenetre"].get(conv_id) != window:
        TOLD["fenetre"][conv_id] = window
        if source == "modele":
            text = _t(
                "Ce modèle a été entraîné pour {} jetons de contexte au plus (le réglage en demande {}) : au-delà il répond moins bien, j'ajuste la conversation à cette taille."
            )
        elif source == "mesure":
            text = _t(
                "Mesuré ici : ce modèle suit bien une conversation de {} jetons (le réglage en demande {}), au-delà il oublie : j'ajuste la conversation à cette taille."
            )
        else:
            text = _t(
                "Le moteur ne donne que {} jetons de contexte par demande (le réglage en demande {}) : j'ajuste la conversation à cette taille. Pour en avoir plus, relance le serveur avec une fenêtre plus grande (llama-server : -c ; LM Studio : longueur du contexte du modèle)."
            )
        emit({"type": "info", "texte": text.format(window, asked)})
    return True


def apply_window(ctx, r):
    """What the tools read of the window: a tool result takes at most a tenth of it (ADR 0019), and "lire" stops before
    that ceiling and says where to resume (its header and its last line fit in it)."""
    ctx["plafond_resultat"] = prompt_layout.result_budget(r["num_ctx"], _m.READ_MAX + 2000)
    ctx["plafond_lecture"] = ctx["plafond_resultat"] - 200
    # `lire_source` reads about a quarter of the window (ADR 0039); `sous_question` asks with the turn's settings, so
    # the side call has the same window and the chat model is not reloaded
    from .. import source_reading

    ctx["plafond_source"] = source_reading.budget(r.get("num_ctx"))
    ctx["requete"] = r


def context_gauge(conv, r=None):
    """Room taken in the context window: Ollama's real figure if there is one (last answer), else an estimate.

    The total is the window really used: the one the last answer had, or else the smallest of the setting, the engine's
    window and the model's trained length (`effective_window`), not the setting alone."""
    r = r or _m.settings()
    if conv.get("jetons"):
        total = int(conv["jetons"].get("total") or 0) or effective_window(r)[0]
        return {"utilise": int(conv["jetons"]["utilise"]), "total": total, "reel": True}
    msgs = [
        {
            "role": "system",
            "content": system_instructions(r) + produced_files.instruction_folder(conv) + _m.text_tasks(conv),
        }
    ]
    if conv.get("resume"):
        msgs.append({"role": "user", "content": conv["resume"]})
    msgs += conv.get("messages", [])
    if conv.get("id"):
        try:
            # The room of the sheet counts in the gauge.
            msgs.append({"role": "user", "content": progress_sheet.text_for_model(conv["id"], r["num_ctx"])})
        except ValueError:
            pass
    tools = mode_tools(dict(r, fiche_active=agent.active_sheet(conv, r)))
    # The tools actually sent, not the whole list.
    return {
        "utilise": estimate(msgs) + len(json.dumps(tools, ensure_ascii=False)) // 3,
        "total": effective_window(r)[0],
        "reel": False,
    }


# (conversation, file, size): the "memory file too long" warning is given only once.
CUTS_TOLD = set()


# Conversation id -> what was already announced (information repeated with every answer no longer informs: it takes
# room for nothing).
TOLD = {
    "reduction": {},
    "rappel": {},
    "connecteurs": {},
    "fenetre": {},
}
# A context reduction is told again only if it grew by at least this much (shortened results + removed messages).
NO_NEW_NOTICE = 6


def announce_reduction(report, emit, ctx, num_ctx):
    """Tell the user, with figures, what was shortened or removed to fit the context window (instead of silently).

    Only once per conversation while the situation does not change: a new notice only if the reduction clearly grew
    (the context is full all the time in a long conversation, saying it with every answer is noise).
    """
    total = sum(report.values()) if report else 0
    ident = (ctx.get("conv") or {}).get("id") or ctx.get("conversation") or "?"
    already = TOLD["reduction"].get(ident, 0)
    if not total or total <= ctx.get("reduction_dite", 0) or (already and total < already + NO_NEW_NOTICE):
        return
    ctx["reduction_dite"] = total
    TOLD["reduction"][ident] = total
    parts = []
    if report["raccourcis"] or report["tronques"]:
        parts.append(
            _t("{} ancien(s) résultat(s) d'outil raccourci(s)").format(report["raccourcis"] + report["tronques"])
        )
    if report["retires"]:
        parts.append(_t("{} échange(s) d'outils retiré(s)").format(report["retires"]))
    if report["tours"]:
        parts.append(_t("{} ancien(s) message(s) retiré(s)").format(report["tours"]))
    emit(
        {
            "type": "info",
            "texte": _t(
                "↧ Pour tenir dans la fenêtre de contexte ({} jetons) : {}. Ce qui a été raccourci peut se relire (outil « lire »). Une fenêtre plus grande (Réglages › Général › Réponses) évite cela."
            ).format(num_ctx, ", ".join(parts)),
        }
    )


def adjust_context(msgs, num_ctx, factor=1.0, tools=None, report=None):
    """Keep the user's request and the latest messages; shrink old tool results, then remove old tool exchanges.

    The total must fit in num_ctx (with room for the answer).
    tools: the tools actually sent (their room is deducted).
    report (a dictionary): receives what was shortened or removed ("raccourcis", "retires", "tronques", "tours"), so
    it can be told to the user.
    """
    report = report if report is not None else {}
    report.update(raccourcis=0, retires=0, tronques=0, tours=0)
    tools_weight = len(json.dumps(_m.TOOLS if tools is None else tools, ensure_ascii=False)) // 3
    budget = int(num_ctx * REQUEST_SHARE * factor) - tools_weight
    # The floor of history_room (a quarter of the window beyond the system message) applies here too: without it, on a
    # small window, the system and the tools took the whole share of the request and even the last exchange was
    # removed (ADR 0018, evaluation suite). The answer always keeps at least 1 - MAX_SHARE of the window; a new
    # attempt (factor < 1) reduces both.
    system_size = estimate(msgs[:1]) if msgs and msgs[0].get("role") == "system" else 0
    budget = max(
        budget, min(system_size + int(num_ctx // 4 * factor), int(num_ctx * MAX_SHARE * factor) - tools_weight)
    )
    msgs = [dict(m) for m in msgs]
    # The user's question, not a message Lutin added at this step: at the last forced step, "You have enough
    # information..." was taken for it, and on a small window the real question left before the tool results
    # (step 7 review).
    last_user = max((i for i, m in enumerate(msgs) if m["role"] == "user" and not m.get(ADDED)), default=-1)
    # Pinned messages are never removed, within a quarter of the budget (the most recent first: beyond that, the
    # oldest become removable again).
    protected, total = set(), 0
    for i in reversed(range(len(msgs))):
        if msgs[i].get("epingle"):
            total += len(json.dumps(msgs[i], ensure_ascii=False)) // 3
            if total <= budget // 4:
                protected.add(id(msgs[i]))

    # The starting request (the first user message still there, before the current question) is never removed:
    # without it, a long conversation loses its goal and the model asks for it again. If too long, it is shortened
    # (a sixth of the budget at most).
    start = next(
        (
            i
            for i in range(1, max(last_user, 0))
            if msgs[i]["role"] == "user"
            and not str(msgs[i].get("content", "")).startswith(("[Résumé", "[Fiche de suivi", "[Extraits"))
        ),
        None,
    )
    if any(str(m.get("content", "")).startswith("[Résumé") for m in msgs[1:]):
        # The summary carries the starting request (start_block): the oldest remaining message is just an old
        # message, it is not worth the last exchange.
        start = None
    if start is not None:
        ceiling = max(300, (budget // 6) * 3)
        if len(str(msgs[start].get("content", ""))) > ceiling:
            msgs[start]["content"] = str(msgs[start]["content"])[:ceiling] + "\n[... demande de départ raccourcie]"
        protected.add(id(msgs[start]))

    def size():
        return estimate(msgs)

    # 0) What the model thought at the earlier steps goes first, the oldest before the others.
    for m in msgs:
        if size() <= budget:
            break
        m.pop(THOUGHT, None)
    # 1) Old tool results are shortened (the two most recent stay whole).
    tool_indexes = [i for i, m in enumerate(msgs) if m["role"] == "tool"]
    for i in tool_indexes[:-2]:
        if size() <= budget:
            break
        if len(msgs[i].get("content", "")) > 500:
            msgs[i]["content"] = (
                msgs[i]["content"][:400]
                + "\n[... résultat ancien raccourci pour économiser le contexte ; relis le fichier si besoin]"
            )
            report["raccourcis"] += 1
    # 2) Then the oldest tool exchanges are removed (never the user's question nor what immediately precedes it).
    i = 1
    while size() > budget and i < len(msgs) - 2:
        if i != last_user and msgs[i]["role"] in ("assistant", "tool") and i > 0 and (last_user < 0 or i > last_user):
            del msgs[i]
            report["retires"] += 1
            continue
        i += 1
    # 3) As a last resort, the latest results are truncated.
    for i in reversed(range(len(msgs))):
        if size() <= budget:
            break
        if msgs[i]["role"] == "tool" and len(msgs[i].get("content", "")) > 1500:
            msgs[i]["content"] = msgs[i]["content"][:1500] + "\n[... tronqué]"
            report["tronques"] += 1
    # 4) Old conversation turns (before the current question) are removed if needed, keeping the system message, the
    # summary and the question.
    while size() > budget and last_user > 2:
        for i in range(1, last_user):
            if (
                msgs[i]["role"] in ("user", "assistant", "tool")
                and id(msgs[i]) not in protected
                and not msgs[i].get(prompt_layout.KEPT)
                and not msgs[i]
                .get("content", "")
                .startswith(("[Résumé", "[Fiche de suivi", "[Extraits", "Compris, je m'appuie"))
            ):
                del msgs[i]
                report["tours"] += 1
                last_user -= 1
                break
        else:
            break
    for m in msgs:
        for name in NOT_SENT:
            m.pop(name, None)
        m.pop(ADDED, None)
        # What is written at the end of a message (the task list) is written here, once the room is settled: a cut
        # result does not take it away.
        prompt_layout.merge_tail(m)
    return msgs


def overflows(conv, r, room=None):
    """True when the history no longer fits in the room the request leaves it.

    Old exchanges are going to be removed from what is sent to the model. The thread reminder then lights up, without
    waiting for a summary or a sheet (before, the oldest messages vanished without a trace).
    """
    room = history_room(conv, r) if room is None else room
    return estimate(conv.get("messages") or []) > room


def start_block(conv):
    """What stands in for the removed start of the conversation, at the head of the history (ADR 0018, decision 2).

    The summary with the starting request word for word, or, in sheet mode, the starting request alone (the sheet
    does not necessarily keep it: the scribe notes a goal only if it is stated). The same in the request and in what
    the reminder believes is sent. [] as long as nothing was removed: the starting request is then still in the
    history.
    """
    start = conv.get("depart") or ""
    if conv.get("resume"):
        text = (
            "[Résumé de la conversation jusqu'ici]\n"
            + (("Demande de départ : " + start + "\n\n") if start else "")
            + conv["resume"]
        )
    elif start:
        text = "[Demande de départ]\n" + start
    else:
        return []
    return [{"role": "user", "content": text}, {"role": "assistant", "content": "Compris, je continue."}]


# Tokens: the headers of the turn blocks and the acknowledgement that follows them.
REMINDERS_MARGIN = 120


def reminders_room(conv, r, tools, sheet=""):
    """Characters the recalled passages (thread and documents) may take without pushing the request past MAX_SHARE.

    What is left once the system, the tools, the start block, the sheet and the question are counted.
    Before, their share was fixed (a tenth of the window): on 4,096 tokens in sheet mode, the request rose to 95% of
    the window, the answer had hardly any room left and an engine could refuse the request (ADR 0018, decision 10).
    """
    # The question; the last exchange yields its place if needed (the reminder puts it back: ADR 0018, decision 7).
    recent = estimate((conv.get("messages") or [])[-1:])
    taken = (
        len(json.dumps(tools, ensure_ascii=False))
        + len(system_instructions(r) + produced_files.instruction_folder(conv))
        + len(sheet)
    ) // 3
    left = int(r["num_ctx"] * MAX_SHARE) - taken - estimate(start_block(conv)) - recent - REMINDERS_MARGIN
    return max(0, left) * prompt_layout.CHARS_PER_TOKEN


def what_the_model_sees(conv, r, tools, sheet="", mask=False):
    """The conversation messages the request will really send, once fitted to the window (ADR 0018).

    The thread reminder does not put back what the model has in front of it, and looks first in what the adjustment
    removes. The request is rebuilt as in the loop's step messages (system, summary, sheet), with the room of the
    excerpts reserved; the system message is not returned.
    """
    msgs = [
        {"role": "system", "content": system_instructions(r) + produced_files.instruction_folder(conv)},
        *start_block(conv),
    ]
    # The excerpts themselves will take this room.
    reserve = "·" * prompt_layout.thread_budget(r["num_ctx"])
    history = list(conv.get("messages") or [])
    if mask:
        history = prompt_layout.mask_old_results(history, removed_result_line)
    msgs += prompt_layout.before_last_question(history, prompt_layout.turn_block(sheet, reserve, ""))
    return adjust_context(msgs, r["num_ctx"], 1.0, tools)[1:]


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CUTS_TOLD)
_context.register(__name__, TOLD, initial=True)
