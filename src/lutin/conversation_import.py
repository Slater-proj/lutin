"""Bringing your history in: the conversations of a ChatGPT or Claude data export become Lutin conversations.

What is read: the `conversations.json` of the export (or the `.zip` that holds it; ChatGPT may split it in
`conversations-000.json`, `conversations-001.json`...). Two shapes are recognised, from their fields and not from a
name: ChatGPT (a tree of messages, `mapping`, of which the branch the person last read is kept) and Claude (a list,
`chat_messages`). Nothing is sent anywhere: the file is read here, from the bytes the page gave.

What is kept: the person's messages and the answers, as text. Tool calls, hidden messages, the reasoning of the other
assistant, pictures and attached files are not (the text of an image reads `[image]`). A message is cut at `MAX_TEXT`
characters and a conversation at `MAX_MESSAGES`, and the cut is written in the text, never silent.

Safety rules:
- an import only **adds**: a conversation already imported (same source, same identifier in the export) is skipped, never
  overwritten, so importing the same file twice changes nothing;
- the identifier of an imported conversation comes from its origin, so that this holds without a table;
- only the roles `user` and `assistant` are written: nothing an export holds can pose as a system instruction or a tool
  result;
- a zip is read member by member, one in memory at a time, with a bound on what they unpack to together (a zip bomb is
  refused);
- the dates of the history are kept (the list keeps its order), the conversation is marked with its source."""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
import zlib
from collections.abc import Iterator
from datetime import UTC, datetime

from .i18n import t as _t

MAX_FILE = 256 * 1024 * 1024  # the export as the page sends it (a zip or the json)
MAX_MESSAGES = 5000
MAX_TEXT = 200_000
MAX_TITLE = 200
MAX_UNPACKED = 512 * 1024 * 1024  # what the files read in a zip may unpack to, all together
SOURCES = ("chatgpt", "claude")
_CITATION = re.compile(chr(0xE200) + "[^" + chr(0xE201) + "]*" + chr(0xE201))  # ChatGPT's mark of a source: cite...
_PRIVATE_USE = re.compile("[" + chr(0xE000) + "-" + chr(0xF8FF) + "]")  # the other marks it writes in this range
_CUT = " […]"


class ImportRefused(ValueError):
    """What the export holds, or the request, cannot be imported; the message says why, to the person."""


def _json_members(data: bytes) -> Iterator[bytes]:
    """The JSON texts of the export: the bytes themselves, or the `conversations*.json` of the zip, one after the other."""
    if data[:2] != b"PK":
        yield data
        return
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ImportRefused(_t("Cette archive .zip est illisible.")) from None
    names = sorted(
        n for n in archive.namelist() if re.fullmatch(r"(?:.*/)?conversations(?:-\d+)?\.json", n, flags=re.IGNORECASE)
    )
    if not names:
        raise ImportRefused(_t("Aucun fichier conversations.json dans cette archive."))
    entries = [archive.getinfo(name) for name in names]
    if sum(entry.file_size for entry in entries) > MAX_UNPACKED:
        raise ImportRefused(_t("Les conversations de l'archive sont trop grosses pour être lues."))
    for entry in entries:
        try:
            # never more than the size announced; only these two methods unpack within a bound (an export uses no other)
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise zipfile.BadZipFile
            with archive.open(entry) as member:
                raw = member.read(entry.file_size + 1)
        except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError):  # cut, damaged, or protected by a password
            raise ImportRefused(_t("Cette archive .zip est illisible.")) from None
        yield raw


def _items(data: bytes) -> Iterator[dict]:
    for raw in _json_members(data):
        try:
            loaded = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, RecursionError):
            raise ImportRefused(_t("Ce fichier n'est pas du JSON : choisis conversations.json de l'export.")) from None
        if isinstance(loaded, dict):
            loaded = [loaded]
        if not isinstance(loaded, list):
            raise ImportRefused(_t("Ce fichier n'est pas un export de conversations."))
        yield from (item for item in loaded if isinstance(item, dict))


def _date(value) -> str:
    """The local time, ISO, to the second, of an epoch (ChatGPT) or an ISO text (Claude); '' when it says nothing."""
    try:
        if isinstance(value, bool):
            return ""
        if isinstance(value, (int, float)):
            moment = datetime.fromtimestamp(float(value), tz=UTC)
        elif isinstance(value, str) and value.strip():
            moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        else:
            return ""
        if moment.tzinfo is not None:
            moment = moment.astimezone().replace(tzinfo=None)
        return moment.isoformat(timespec="seconds")
    except (ValueError, OverflowError, OSError):
        return ""


def _clean(text: str) -> str:
    return _PRIVATE_USE.sub("", _CITATION.sub("", text)).strip()


def _chatgpt_text(content) -> str:
    """The text of a ChatGPT message: plain text and text with pictures; code, tool output and reasoning give ''."""
    if not isinstance(content, dict) or content.get("content_type") not in ("text", "multimodal_text"):
        return ""
    parts = content.get("parts")
    if not isinstance(parts, list):
        return ""
    pieces = [p if isinstance(p, str) else "[image]" for p in parts if isinstance(p, (str, dict))]
    return _clean("\n".join(pieces))


def _stamp(node) -> float:
    try:
        return float(((node or {}).get("message") or {}).get("create_time") or 0)
    except (TypeError, ValueError):
        return 0.0


def _chatgpt_branch(mapping: dict, current) -> list[dict]:
    """The nodes of the branch the person last read, from the first to the last message."""
    node = mapping.get(current) if isinstance(current, str) else None
    if node is None:  # no pointer: the latest leaf
        leaves = [n for n in mapping.values() if isinstance(n, dict) and not n.get("children")]
        node = max(leaves, key=_stamp, default=None)
    chain, seen = [], set()
    while isinstance(node, dict) and id(node) not in seen:
        seen.add(id(node))
        chain.append(node)
        node = mapping.get(node.get("parent")) if node.get("parent") else None
    return chain[::-1]


def _chatgpt(item: dict) -> dict | None:
    mapping = item.get("mapping")
    if not isinstance(mapping, dict):
        return None
    messages = []
    for node in _chatgpt_branch(mapping, item.get("current_node")):
        message = node.get("message")
        if not isinstance(message, dict):
            continue
        role = (message.get("author") or {}).get("role")
        if role not in ("user", "assistant") or (message.get("metadata") or {}).get(
            "is_visually_hidden_from_conversation"
        ):
            continue
        text = _chatgpt_text(message.get("content"))
        if text:
            messages.append({"role": role, "content": text})
    return {
        "source": "chatgpt",
        "origin": str(item.get("conversation_id") or item.get("id") or ""),
        "title": item.get("title"),
        "created": _date(item.get("create_time")),
        "updated": _date(item.get("update_time")),
        "messages": messages,
    }


def _claude_text(message: dict) -> str:
    blocks = message.get("content")
    if isinstance(blocks, list):
        pieces = [b.get("text") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
        joined = "\n".join(p for p in pieces if isinstance(p, str))
        if joined.strip():
            return _clean(joined)
    text = message.get("text")
    return _clean(text) if isinstance(text, str) else ""


def _claude(item: dict) -> dict | None:
    sent = item.get("chat_messages")
    if not isinstance(sent, list):
        return None
    messages = []
    for message in sent:
        if not isinstance(message, dict):
            continue
        role = {"human": "user", "assistant": "assistant"}.get(message.get("sender"))
        text = _claude_text(message)
        if role and text:
            messages.append({"role": role, "content": text})
    return {
        "source": "claude",
        "origin": str(item.get("uuid") or ""),
        "title": item.get("name"),
        "created": _date(item.get("created_at")),
        "updated": _date(item.get("updated_at")),
        "messages": messages,
    }


def read_export(data: bytes) -> list[dict]:
    """The conversations of an export, normalised: `{source, origin, title, created, updated, messages}`, newest last
    by their last change. Raises `ImportRefused` when nothing in the file is a conversation of a known shape."""
    found = []
    for item in _items(data):
        conversation = _chatgpt(item) if "mapping" in item else _claude(item) if "chat_messages" in item else None
        if conversation is not None:
            found.append(conversation)
    if not found:
        raise ImportRefused(_t("Aucune conversation reconnue : les exports de ChatGPT et de Claude sont lus."))
    found.sort(key=lambda c: c["updated"] or c["created"])
    return found


def preview(data: bytes) -> dict:
    """What the file holds, without writing anything: `{sources, conversations, messages, empty, oldest, newest}`."""
    found = read_export(data)
    kept = [c for c in found if c["messages"]]
    dates = sorted(d for c in kept for d in (c["created"],) if d)
    return {
        "sources": sorted({c["source"] for c in found}),
        "conversations": len(kept),
        "messages": sum(len(c["messages"]) for c in kept),
        "empty": len(found) - len(kept),
        "oldest": dates[0][:10] if dates else "",
        "newest": dates[-1][:10] if dates else "",
    }


def identifier(conversation: dict) -> str:
    """The identifier an imported conversation always gets: twelve hexadecimal digits from its source and its own id."""
    seed = "{}:{}:{}".format(conversation["source"], conversation["origin"], conversation["created"])
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]


def build(conversation: dict) -> tuple[dict, int]:
    """The stored form of one normalised conversation, and the number of messages that had to be cut."""
    cut = 0
    messages = []
    for message in conversation["messages"][:MAX_MESSAGES]:
        text = message["content"]
        if len(text) > MAX_TEXT:
            text, cut = text[: MAX_TEXT - len(_CUT)] + _CUT, cut + 1
        messages.append({"role": message["role"], "content": text})
    if len(conversation["messages"]) > MAX_MESSAGES:
        messages.append({"role": "assistant", "content": _t("[La suite de cette conversation n'a pas été importée.]")})
        cut += 1
    title = " ".join(str(conversation.get("title") or "").split())[:MAX_TITLE] or _t("Conversation importée")
    created = conversation["created"] or conversation["updated"] or datetime.now().isoformat(timespec="seconds")
    stored = {
        "id": identifier(conversation),
        "titre": title,
        "date": created,
        "maj": conversation["updated"] or created,
        "messages": messages,
        "resume": "",
        "importee": conversation["source"],
    }
    return stored, cut


def import_export(data: bytes, store, newest: int = 0) -> dict:
    """Writes the conversations of the export that are not there yet; `newest` > 0 keeps only that many of the latest.

    `store` is the module with `exists` and `write` (lutin.store): the caller owns the data folder.
    Answers `{imported, already, empty, cut, sources}`."""
    found = read_export(data)
    kept = [c for c in found if c["messages"]]
    if newest > 0:
        kept = kept[-newest:]
    imported = already = cut_total = 0
    for conversation in kept:
        stored, cut = build(conversation)
        if store.exists(stored["id"]):
            already += 1
            continue
        store.write(stored)
        imported, cut_total = imported + 1, cut_total + cut
    return {
        "imported": imported,
        "already": already,
        "empty": len(found) - len([c for c in found if c["messages"]]),
        "cut": cut_total,
        "sources": sorted({c["source"] for c in found}),
    }
