"""Personal data stays here (ADR 0057, part 4): what goes to the Internet carries stand-ins, and the answer gets the real
values back.

An e-mail address becomes `[EMAIL_1]`, a phone number `[PHONE_1]`, and so on for bank accounts, cards and the name of the
account in a path. The same value keeps its stand-in for the whole conversation, so the model can still tell two people
apart and the start of the conversation stays the same from one request to the next. The answer, its reflection and the
arguments of its tool calls are put back before anything reads them.

The table lives in memory only, one per conversation, and is never written: after a restart it is made again from the
conversation. Only what has a recognisable form is found. The name of a person or a street in a sentence is not, and the
pages say so.

Secrets are another matter: they are masked for good by `secret_detector`, and never put back.
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict

from . import app_context as _context
from .outbound import _CARD, _EMAIL, _IBAN, _PHONE, _luhn

TABLES_MAX = 200
_ACCOUNT = re.compile(r"(?i)(?<=[A-Z]:\\Users\\)[^\\/\s\"'<>|]+|(?i:(?<=/home/)|(?<=/Users/))[^\\/\s\"'<>|]+")
_ACCOUNT_ESCAPED = re.compile(r"(?i)(?<=[A-Z]:\\\\Users\\\\)[^\\/\s\"'<>|]+")
_SHARED_ACCOUNTS = {"public", "default", "shared", "all"}
_STAND_IN = re.compile(r"\[(?:EMAIL|PHONE|IBAN|CARD|ACCOUNT)_\d{1,4}\]")
# The start of a stand-in at the end of a piece of the stream: the rest comes with the next one.
_BEGUN = re.compile(r"\[(?:[A-Z]{0,7}|(?:EMAIL|PHONE|IBAN|CARD|ACCOUNT)_\d{0,4})$")
_LOCK = threading.Lock()
_TABLES: OrderedDict[str, Table] = OrderedDict()
_context.register(__name__, _TABLES)


def _is_card(text):
    digits = re.sub(r"\D", "", text)
    return 13 <= len(digits) <= 19 and _luhn(digits)


# In this order: an account number is not to be read as a phone number.
_KINDS = (
    ("EMAIL", _EMAIL, None),
    ("IBAN", _IBAN, None),
    ("CARD", _CARD, _is_card),
    ("PHONE", _PHONE, None),
    ("ACCOUNT", _ACCOUNT_ESCAPED, lambda text: text.casefold() not in _SHARED_ACCOUNTS),
    ("ACCOUNT", _ACCOUNT, lambda text: text.casefold() not in _SHARED_ACCOUNTS),
)


class Table:
    """The stand-ins of a conversation."""

    def __init__(self):
        self.values, self.names, self.counters = {}, {}, {}
        self.lock = threading.Lock()

    def _name(self, kind, value):
        with self.lock:
            if value not in self.names:
                self.counters[kind] = self.counters.get(kind, 0) + 1
                name = f"[{kind}_{self.counters[kind]}]"
                self.names[value], self.values[name] = name, value
            return self.names[value]

    def hide_text(self, text, found):
        """`text` with its personal data replaced; `found` gets the stand-ins used."""
        for kind, pattern, guard in _KINDS:

            def replace(match, kind=kind, guard=guard):
                value = match.group(0)
                tail = value[len(value.rstrip(" -")) :]  # a pattern may take the space that follows a number
                value = value[: len(value) - len(tail)]
                if guard is not None and not guard(value):
                    return match.group(0)
                name = self._name(kind, value)
                found.add(name)
                return name + tail

            text = pattern.sub(replace, text)
        return text

    def hide(self, value, found):
        """The same for every text of a request but its pictures."""
        if isinstance(value, str):
            return self.hide_text(value, found)
        if isinstance(value, dict):
            return {key: inner if key == "images" else self.hide(inner, found) for key, inner in value.items()}
        return [self.hide(item, found) for item in value] if isinstance(value, list) else value

    def restore(self, value):
        """The real values back in a text, or in every text of a structure."""
        if isinstance(value, str):
            return _STAND_IN.sub(lambda match: self.values.get(match.group(0), match.group(0)), value)
        if isinstance(value, dict):
            return {key: self.restore(inner) for key, inner in value.items()}
        return [self.restore(item) for item in value] if isinstance(value, list) else value


def table(conversation):
    """The table of a conversation; one of its own for a request that belongs to none."""
    if not conversation:
        return Table()
    with _LOCK:
        found = _TABLES.pop(conversation, None) or Table()
        _TABLES[conversation] = found
        while len(_TABLES) > TABLES_MAX:
            _TABLES.popitem(last=False)
        return found


class Restorer:
    """Puts the real values back in a stream, where a stand-in may be cut between two pieces."""

    def __init__(self, names):
        self.names, self.held = names, {"content": "", "thinking": ""}

    def event(self, event):
        """The event with its real values, or None when all of it is held back until the next one."""
        message = event.get("message") if isinstance(event, dict) else None
        if not isinstance(message, dict):
            return event
        message = dict(message)
        for key in self.held:
            if isinstance(message.get(key), str) and message[key]:
                text = self.held[key] + message[key]
                begun = _BEGUN.search(text)
                self.held[key] = text[begun.start() :] if begun else ""
                message[key] = self.names.restore(text[: begun.start()] if begun else text)
        if message.get("tool_calls"):
            message["tool_calls"] = self.names.restore(message["tool_calls"])
        empty = not event.get("done") and not any(message.get(key) for key in (*self.held, "tool_calls"))
        return None if empty else dict(event, message=message)

    def rest(self):
        """What was held back and turned out not to be a stand-in, as a last event, or None."""
        held = {key: text for key, text in self.held.items() if text}
        self.held = {"content": "", "thinking": ""}
        return {"message": {"role": "assistant", **held}, "done": False} if held else None
