"""The rest of an answer that has no end: stopped by the person, cut by the network or at its longest. The model goes on from the last word, and what it
writes is added to the same answer.

llama-server and Ollama go on from a last message of the assistant as if they had just written it. Another service would answer that message, or refuse
it: it is asked to go on in words, and what it repeats of the end is left out. No tool here: an answer goes on, it does not start to act."""

import re

from .. import agent, lutin_guide  # names that tests replace on lutin.agent are read through it at call time
from ..i18n import t as _t
from . import loop
from .model_call import CUT_CALL, UNFINISHED, _call_model
from .turn import timestamp

ASKED = (
    "[Ta réponse ci-dessus a été coupée. Écris seulement la suite, à partir du dernier mot : ne répète rien, ne salue pas, "
    "n'annonce pas que tu continues.]"
)
REPEATED = (12, 600)  # characters: a shorter repeat is chance, a longer one is looked for only as the whole answer


def target(conv):
    """The answer that can go on: the last message, when it is an answer in words. None otherwise."""
    last = (conv.get("messages") or [{}])[-1]
    if last.get("role") != "assistant" or last.get("tool_calls") or not str(last.get("content") or "").strip():
        return None
    return last


def joined(before: str, after: str, in_words: bool = False) -> str:
    """The answer and its rest, without what the rest repeats. `in_words`: the model was asked to go on, it does not know
    whether the last word was whole; a space is safer than two words glued."""
    if after.lstrip().startswith(before.strip()):
        return before + after.lstrip()[len(before.strip()) :]
    text = after.lstrip() if before[-1:].isspace() else after
    for size in range(min(REPEATED[1], len(before), len(text.lstrip())), REPEATED[0] - 1, -1):
        if before.endswith(text.lstrip()[:size]):
            return before + text.lstrip()[size:]
    glued = in_words and re.search(r"[\w,;:.!?)»]$", before) and re.match(r"[\w(«]", text)
    return before + (" " if glued else "") + text


def answer(conv, r, emit, ctx, stop):
    """The turn that goes on with the last answer."""
    first = target(conv)
    if first is None:
        raise ValueError(_t("Il n'y a pas de réponse à continuer."))
    place, before = len(conv["messages"]) - 1, first["content"]
    r["reflexion"] = False  # it was thought already, and a reflection cannot come in the middle of an answer
    prepared = loop._prepare_loop(conv, r, emit, ctx)
    ctx["outils_autorises"] = set()
    in_words = False
    try:
        while True:
            engine = agent.current_engine(r)
            in_words = not getattr(engine, "goes_on", lambda model: False)(r["modele"])
            messages = loop._step_messages(conv, r, emit, prepared, 0, False, None)
            if in_words:
                messages.append({"role": "user", "content": ASKED, loop.ADDED: True})
            body, caps, flat = loop._prepare_request(conv, r, emit, ctx, messages, [], 0, True)
            finished, again, content, _reasoning, _calls = _call_model(
                conv, r, emit, ctx, stop, body, messages, [], caps, flat
            )
            ctx.pop(CUT_CALL, None)  # no tool here: what looked like a call is not run, nor asked for again
            if not again:  # else another engine takes over: the same answer goes on there
                break
        if content.strip():
            rest = {"role": "assistant", "content": content, "ts": timestamp()}
            if not finished or ctx.pop("length_reached", False):
                rest[UNFINISHED] = "length" if finished else "cut"
            conv["messages"].append(loop.stamped(rest, ctx))
    finally:
        # stopped in the middle, what was written is there too (`model_call`)
        if len(conv["messages"]) > place + 1:
            rest = conv["messages"].pop()
            whole = {key: value for key, value in first.items() if key not in (UNFINISHED, lutin_guide.SAID)}
            whole.update({key: value for key, value in rest.items() if key not in ("role", "ts")})
            whole["content"] = joined(before, rest["content"], in_words)
            conv["messages"][place] = whole
