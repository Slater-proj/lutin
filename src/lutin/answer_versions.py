"""The other versions of a request and of what followed it: asking again or rewriting a message keeps what was there, one goes from one to another.

`message["versions"]` of the request on screen says where one is (`{id, at, count}`); what is not on screen waits in `conv["asides"][id]`, the other
versions in their order: each is the end of the conversation from that request on. A version can hold requests that have versions of their own.
Only the conversation changes: a file changed by an answer stays as it is (« Go back to here » is what puts files back, `lutin.rewind`)."""

from __future__ import annotations

import json
import secrets

from .i18n import t as _t

KEY, ASIDES = "versions", "asides"
MOST = 10  # versions of one request
ROOM = 400_000  # characters set aside in one conversation: it is read and written whole


def every_message(conv):
    """Every message of the conversation, those set aside included: what they name (an image, a file) is still in use."""
    yield from conv.get("messages") or []
    for waiting in (conv.get(ASIDES) or {}).values():
        for tail in waiting:
            yield from tail


def _reachable(conv, tails=()):
    """The ids of `asides` that a message on screen, or one of a version it leads to, still names."""
    asides, found, todo = conv.get(ASIDES) or {}, set(), [conv.get("messages") or [], *tails]
    while todo:
        for message in todo.pop():
            ident = (message.get(KEY) or {}).get("id")
            if ident in asides and ident not in found:
                found.add(ident)
                todo += asides[ident]
    return found


def set_aside(conv, index) -> dict | None:
    """Takes the messages from `index` (a request) out of the conversation and keeps them as a version. Returns what the
    request that takes their place carries as its `versions`, None when there was no answer to keep."""
    messages = conv["messages"]
    tail = messages[index:]
    del messages[index:]
    here = tail[0].pop(KEY, None) or {}
    asides = conv.setdefault(ASIDES, {})
    ident = here.get("id") if here.get("id") in asides else ""
    others = asides.pop(ident, [])
    at = min(int(here.get("at") or 0), len(others))
    if any(m.get("role") == "assistant" and str(m.get("content") or "").strip() for m in tail[1:]):
        others = [*others[:at], tail, *others[at:]]
    while others and (len(others) >= MOST or len(json.dumps(others, ensure_ascii=False)) > ROOM):
        others.pop(0)  # the oldest first
    if others:
        ident = ident or secrets.token_hex(4)
        asides[ident] = others
    kept = _reachable(conv, others)
    conv[ASIDES] = {key: value for key, value in asides.items() if key in kept or key == ident}
    if not conv[ASIDES]:
        del conv[ASIDES]
    return {"id": ident, "at": len(others), "count": len(others) + 1} if others else None


def rewrite(conv, index, text) -> None:
    """The person corrects an answer: the model goes on from the corrected words. Marked `edited`: they are no longer only the
    model's. ValueError for what is not an answer in words."""
    messages = conv.get("messages") or []
    message = messages[index] if isinstance(index, int) and 0 <= index < len(messages) else {}
    if message.get("role") != "assistant" or not str(message.get("content") or "").strip():
        raise ValueError(_t("Seule une réponse écrite se corrige."))
    if not isinstance(text, str) or not text.strip() or len(text) > 200_000:
        raise ValueError(_t("Écris un texte (200 000 caractères au plus)."))
    message.update(content=text.strip(), edited=True)


def show(conv, index, at) -> None:
    """Puts the version `at` (from 0) of the request `index` on screen, in the place of the one that is there. ValueError when
    there is no such version."""
    messages = conv.get("messages") or []
    here = messages[index].get(KEY) if isinstance(index, int) and 0 <= index < len(messages) else None
    others = (conv.get(ASIDES) or {}).get((here or {}).get("id"))
    if not others or isinstance(at, bool) or not isinstance(at, int) or not 0 <= at <= len(others):
        raise ValueError(_t("Cette version n'existe plus : recharge la conversation."))
    if at == here["at"]:
        return
    tail = messages[index:]
    del messages[index:]
    tail[0].pop(KEY, None)
    every = [*others[: here["at"]], tail, *others[here["at"] :]]
    chosen = every.pop(at)
    conv[ASIDES][here["id"]] = every
    messages += [dict(chosen[0], **{KEY: {"id": here["id"], "at": at, "count": len(every) + 1}}), *chosen[1:]]
    conv["taches"] = []  # the task list and the figure of the context were those of the other version
    conv.pop("jetons", None)
