"""The same request answered by another model of this machine, beside the first answer (3.0 C.2).

The other model reads what the conversation says, without tools, memory or instructions: it is a look at how it answers, not a turn. Its answer is
held in memory only, until the person keeps it: it then takes the place of the first one, which is held in its turn, so that one can go back.
Another model may push the first one out of the graphics card: the person is told before (the page).
"""

import re
import threading
import time

from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .. import app_context as _context
from .. import attachments, gate
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .context import adjust_context, compute_speed
from .engine import is_near

TIMEOUT_S = 300  # the first piece can wait for the model to be loaded
MAX_CHARS = 200_000
MOST_HELD = 8  # conversations whose comparison is kept
SYSTEM = (
    "You are a careful assistant. Answer the last request of the conversation, in its language. You have no tool here: "
    "say so if the request cannot be answered without one."
)
# conversation -> its second answer: one at a time, a new one replaces it
HELD: dict = {}
_LOCK = threading.Lock()


def _place(conv) -> tuple[int, int]:
    """(the last request, the last answer after it) in the messages, or ValueError."""
    messages = conv.get("messages") or []
    asked = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    said = max(
        (i for i, m in enumerate(messages) if m.get("role") == "assistant" and str(m.get("content") or "").strip()),
        default=-1,
    )
    if asked < 0 or said < asked:
        raise ValueError(_t("Il n'y a pas encore de réponse à comparer."))
    if messages[asked].get("images"):
        raise ValueError(_t("Une demande avec une image ne se compare pas encore."))
    return asked, said


def _messages(conv, asked, r) -> list[dict]:
    """What the conversation says up to the request, in plain words: the calls of the tools and their results are left out."""
    told = attachments.for_model(conv["messages"][: asked + 1], max(4000, int(r["num_ctx"] * 1.5)), asked)
    plain = [
        {"role": m["role"], "content": str(m["content"])}
        for m in told
        if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()
    ]
    start = "\n\n".join(str(conv[key]) for key in ("depart", "resume") if conv.get(key))
    return [{"role": "system", "content": SYSTEM + ("\n\n" + start if start else "")}, *plain]


def _without_thinking(text: str) -> str:
    return re.sub(r"(?s)<think>.*?(?:</think>|$)", "", text).lstrip()


def start(ident, conv, r, model):
    """Asks `model` in the background; `state` follows it."""
    asked, said = _place(conv)
    if not is_near(agent.current_engine(dict(r, machine=""))):
        raise ValueError(_t("La comparaison demande un modèle de cette machine : le moteur choisi est en ligne."))
    r = dict(r, modele=model, machine="")
    entry = {
        "model": model,
        "first": str(conv["messages"][said].get("content") or ""),
        "at": said,
        "count": len(conv["messages"]),
        "text": "",
        "state": "running",
        "error": "",
        "kept": False,
        "started": time.time(),
        "seconds": 0.0,
        "tokens_per_s": None,
        "tokens": 0,
        "stop": threading.Event(),
    }
    body = {
        "model": model,
        "stream": True,
        "think": False,
        "options": _m.model_options(r, r["temperature"]),
        "messages": adjust_context(_messages(conv, asked, r), r["num_ctx"], 1.0, [], {}),
    }
    engine, origin = agent.current_engine(r), gate.of_settings(r, gate.CONVERSATION)
    with _LOCK:
        cancel(ident)
        HELD[ident] = entry
        ended = [held for held, one in HELD.items() if one["state"] != "running"]
        for old in ended[: max(0, len(HELD) - MOST_HELD)]:
            cancel(old)

    def work():
        raw, told = "", []
        try:
            # another model to load beside the first one: the same guard as before any answer
            if not _m.check_before_request(r, lambda event: told.append(str(event.get("texte") or "")), ident):
                raise ValueError(" ".join(told) or _t("Pas assez de mémoire pour ce modèle."))
            with gate.chat_stream(engine, body, TIMEOUT_S, origin) as stream:
                for piece in stream:
                    if entry["stop"].is_set():
                        break
                    if piece.get("error"):
                        raise ValueError(str(piece["error"])[:300])
                    raw += (piece.get("message") or {}).get("content") or ""
                    entry["text"] = _without_thinking(raw)[:MAX_CHARS]
                    if piece.get("done"):
                        speed = compute_speed(piece)
                        entry["tokens"] = int(piece.get("eval_count") or 0)
                        entry["tokens_per_s"] = speed["ecriture"] if speed else None
                        break
            if not entry["text"].strip() and not entry["stop"].is_set():
                raise ValueError(_t("Le modèle n'a rien répondu."))
            state_reached = "stopped" if entry["stop"].is_set() else "done"
        except Exception as error:  # noqa: BLE001 — told to the page
            _m.log_event(f"Deuxième réponse ({model}) : {error!r}")
            entry["error"], state_reached = str(error) or error.__class__.__name__, "failed"
        entry["seconds"] = round(time.time() - entry["started"], 1)
        entry["state"] = state_reached

    threading.Thread(target=work, daemon=True, name="second-answer").start()
    return state(ident)


def state(ident):
    """`{state, model, text, first, error, kept, seconds, tokens, tokens_per_s}`, or None."""
    entry = HELD.get(ident)
    if entry is None:
        return None
    running = entry["state"] == "running"
    seconds = round(time.time() - entry["started"], 1) if running else entry["seconds"]
    keys = ("state", "model", "text", "first", "error", "kept", "tokens", "tokens_per_s")
    return {**{key: entry[key] for key in keys}, "seconds": seconds}


# What a message says of the answer it holds, and that would be false of another one: its thinking, where its request went,
# and that it was stopped before its end.
OF_THE_ANSWER = ("reflexion", "sent_to", "unfinished")


def keep(ident, conv, second=True):
    """Puts the second answer in the place of the first one (`second` false: the first one back) and saves the conversation, whose seat the caller
    holds. ValueError when it is not written, or when the conversation went on since."""
    entry = HELD.get(ident)
    if entry is None or entry["state"] == "running" or not entry["text"].strip():
        raise ValueError(_t("Cette réponse n'est pas encore écrite."))
    messages = conv.get("messages") or []
    now = entry["text"] if entry["kept"] else entry["first"]
    if len(messages) != entry["count"] or str(messages[entry["at"]].get("content") or "") != now:
        raise ValueError(_t("La conversation a continué depuis : la réponse n'est plus à remplacer."))
    message = messages[entry["at"]]
    entry.setdefault("aside", {key: message[key] for key in OF_THE_ANSWER if key in message})
    message["content"] = entry["text"] if second else entry["first"]
    for key in OF_THE_ANSWER:
        message.pop(key, None)
    if not second:
        message.update(entry["aside"])
    entry["kept"] = second
    _m.conv_write(conv)
    return state(ident)


def cancel(ident):
    """Stops it and forgets it."""
    entry = HELD.pop(ident, None)
    if entry is not None:
        entry["stop"].set()


def _close():
    for ident in list(HELD):
        cancel(ident)
    return []


_context.register(__name__, HELD, close=_close)
