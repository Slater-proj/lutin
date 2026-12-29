"""Put the messages of a request in an order every chat template accepts.

A template (Jinja, inside the model) may refuse a conversation for the order of its roles only: Mistral's want « user,
assistant, user… » once the tool calls and their results are set apart, Gemma's too, and several want one system message, the
first. Lutin's own requests break that rule in ordinary use: notes added before the last question, a form that ends a
turn on a tool result, a question asked again after a stop. The engine then answers 400, which looked like « this model
refuses the tools ». Here the same words are sent, in the order all of them take."""

from .i18n import t as _t


# What stands for the answer that never came between a tool result and the person's next message.
ACKNOWLEDGED = "OK."


def _parts(content):
    if isinstance(content, list):
        return content
    return [{"type": "text", "text": str(content)}] if str(content).strip() else []


def _joined(first, second):
    """Two messages of the same role as one: the texts one under the other, the pictures and the sounds of both."""
    merged = {**first, **{name: value for name, value in second.items() if name not in ("role", "content")}}
    contents = [message.get("content") or "" for message in (first, second)]
    if any(isinstance(content, list) for content in contents):  # OpenAI's form: a picture is a part of the content
        merged["content"] = [part for content in contents for part in _parts(content)]
    else:
        merged["content"] = "\n\n".join(str(text) for text in contents if str(text).strip())
    for name in ("images", "audio"):
        both = [*(first.get(name) or ()), *(second.get(name) or ())]
        if both:
            merged[name] = both
    return merged


def in_order(messages):
    """The same messages: one system message, first; then the person and the assistant in turn, tool calls aside.

    Nothing is changed in a list that is already so (the very same objects are given back): the engine keeps what it read."""
    output = []
    for message in messages or []:
        role = message.get("role")
        last = output[-1] if output else None
        if role == "system" and last is not None:
            if last.get("role") == "system":
                output[-1] = _joined(last, message)
                continue
            # A later instruction: only the first message may be the system's.
            message, role = dict(message, role="user"), "user"
        if role == "assistant" and not message.get("tool_calls"):
            if not _parts(message.get("content") or ""):
                continue  # an answer cut before its first word: several templates refuse an empty message
            if last is None or last.get("role") == "system":
                output.append({"role": "user", "content": _t("(début de la conversation retiré)")})
            elif last.get("role") == "assistant" and not last.get("tool_calls"):
                output[-1] = _joined(last, message)
                continue
        elif role == "user" and last is not None:
            if last.get("role") == "user":
                output[-1] = _joined(last, message)
                continue
            if last.get("role") == "tool" or last.get("tool_calls"):
                output.append({"role": "assistant", "content": ACKNOWLEDGED})
        elif role == "assistant" and (last is None or last.get("role") == "system"):
            output.append({"role": "user", "content": _t("(début de la conversation retiré)")})
        output.append(message)
    return output


def one_call_each(messages):
    """The same calls, one per message, each followed by its result (OpenAI's form): some templates take no more."""
    results = {message.get("tool_call_id"): message for message in messages if message.get("role") == "tool"}
    output, moved = [], set()
    for message in messages:
        calls = message.get("tool_calls") or ()
        if len(calls) < 2:
            if message.get("role") != "tool" or message.get("tool_call_id") not in moved:
                output.append(message)
            continue
        for rank, call in enumerate(calls):
            one = dict(message, tool_calls=[call])
            if rank:  # what was said and thought before the calls is said once
                one["content"] = ""
                one.pop("reasoning_content", None)
            output.append(one)
            if call.get("id") in results:
                output.append(results[call["id"]])
                moved.add(call["id"])
    return output
