"""Search of past conversations, message by message, without any model call (MEMORY-008, scenarios S3-5 and S4-6).

A hit is one original message, as it was stored: its words are never rewritten, summarised or completed. It comes with
its date, its type, and its place (the conversation, the position of the message in it, the machine it came from when it
was brought from another). Nothing here reads a vector, calls an engine or goes on the network: the words are matched
in the stored text (accents and case ignored, the start of a word, every word needed in the same message), the filters
are plain comparisons.

Filters, all optional and combined:

- `since`, `until`: dates (YYYY-MM-DD), both included. A message is dated by its own `ts`; a message stored without one
  (older conversations) takes the creation date of its conversation, and the hit says so (`date_source`).
- `project`: the id of a project, or `none` for the conversations of no project (after the data update M-4).
- `type`: `user` (what the person wrote), `assistant` (an answer), `tool_call` (an answer that calls tools; given with
  its calls as they were made, and only with this type are the names and arguments of the calls searched: the word
  index of the conversations does not hold them), `tool_result` (what a tool returned).
- No filter by agent: a conversation does not record one yet, so the parameter does not exist (a call that gives it
  fails). It will be added when the record exists.

What is not searched: the thinking of the model, the summary of a long conversation (`resume`) and the instructions
Lutin adds to the model during a turn (they are not messages of the person), so that a hit is never a summary shown as
a quote. The ranking is lexical: the message that repeats the words most, then the most recent; without words, the
most recent first.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date

from . import store
from .i18n import t as _t

TYPES = ("user", "assistant", "tool_call", "tool_result")
TEXT_MAX = 8000  # characters of a message given back whole; beyond, cut with `truncated` and the real `length`
LIMIT_DEFAULT = 50
LIMIT_MAX = 200
QUERY_MAX = 200
CANDIDATES = 500  # conversations the word index may hand over before the messages are read
ADDED = "consigne_ajoutee"  # the mark of an instruction Lutin added to the model (agent.context.ADDED; a test compares)


def _tokens(text: str) -> list[str]:
    flat = unicodedata.normalize("NFKD", str(text).lower())
    return re.findall(r"\w+", "".join(char for char in flat if not unicodedata.combining(char)))


def _day(value: str, name: str) -> str:
    if value == "":
        return ""
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(_t("« {} » doit être une date AAAA-MM-JJ.").format(name)) from None
    return value


def _kind(message: dict) -> str:
    role = message.get("role")
    if role == "user":
        return "user"
    if role == "tool":
        return "tool_result"
    if role == "assistant":
        return "tool_call" if message.get("tool_calls") else "assistant"
    return ""


def _content(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # parts: only the texts
        return "\n".join(part.get("text", "") for part in content if isinstance(part, dict) and part.get("text"))
    return ""


def _searched(message: dict, text: str, wanted: str) -> str:
    calls = message.get("tool_calls")
    return text + ("\n" + json.dumps(calls, ensure_ascii=False) if calls and wanted == "tool_call" else "")


def _candidates(connection, words: list[str], project, since: str, indexed: bool) -> list:
    has_project = any(row[1] == "project" for row in connection.execute("PRAGMA table_info(conversations)"))
    where, args = [], []
    if since:
        where.append("substr(c.maj, 1, 10) >= ?")
        args.append(since)
    if project is not None:
        if not has_project:
            if project != "none":
                return []
        else:
            where.append("c.project = ?")
            args.append("" if project == "none" else project)
    columns = "c.id, c.titre, c.maj, c.origine, c.fields" + (", c.project" if has_project else ", '' AS project")
    sql = f"SELECT {columns} FROM conversations c"
    if words and indexed and store._STATE["fts"]:
        expression = " ".join('"{}"*'.format(word.replace('"', "")) for word in words)
        sql += f" JOIN (SELECT conversation FROM search WHERE search MATCH ? LIMIT {CANDIDATES}) s ON s.conversation = c.id"
        args.insert(0, expression)
    if where:
        sql += " WHERE " + " AND ".join(where)
    return connection.execute(sql + " ORDER BY c.maj DESC", args).fetchall()


def search(
    query: str = "",
    *,
    since: str = "",
    until: str = "",
    project: str | None = None,
    type: str = "",  # noqa: A002  (the name of the filter in the API)
    limit: int = LIMIT_DEFAULT,
) -> dict:
    """The messages that hold every word of `query` and pass the filters: {query, total, limit, hits}, each hit
    {conversation, title, project, position, type, date, date_source, source, text, length, truncated, exact,
    tool_calls?}. ValueError for a query that is too long, a date that is not one, an unknown type."""
    query = str(query or "").strip()
    if len(query) > QUERY_MAX:
        raise ValueError(_t("Valeur invalide pour « {} » (attendu : {}).").format("q", QUERY_MAX))
    since, until = _day(since, "since"), _day(until, "until")
    if since and until and since > until:
        raise ValueError(_t("« since » est après « until »."))
    if type and type not in TYPES:
        raise ValueError(_t("Type de message inconnu : {}.").format(", ".join(TYPES)))
    if project is not None and (not isinstance(project, str) or len(project) > 100):
        raise ValueError(_t("Valeur invalide pour « {} » (attendu : {}).").format("project", 100))
    limit = max(1, min(int(limit), LIMIT_MAX))
    words = _tokens(query)
    found = []
    with store.LOCK:  # one connection for every thread: a query at a time
        connection = store.ready()
        for conversation in _candidates(connection, words, project, since, type != "tool_call"):
            try:
                created = str(json.loads(conversation["fields"]).get("date") or "")
            except (ValueError, AttributeError):
                created = ""
            fallback = created or str(conversation["maj"])
            rows = connection.execute(
                "SELECT position, body FROM messages WHERE conversation = ? ORDER BY position", (conversation["id"],)
            ).fetchall()
            for row in rows:
                hit = _hit(row, conversation, fallback, words, since, until, type)
                if hit:
                    found.append(hit)
    found.sort(key=lambda h: h["date"], reverse=True)
    found.sort(key=lambda h: -h["_score"])  # stable: equal scores keep the newest first
    for hit in found:
        del hit["_score"]
    return {"query": query, "total": len(found), "limit": limit, "hits": found[:limit]}


def _hit(row, conversation, fallback: str, words: list[str], since: str, until: str, wanted: str) -> dict | None:
    try:
        message = json.loads(row["body"])
    except ValueError:
        return None
    if not isinstance(message, dict) or message.get(ADDED):
        return None
    kind = _kind(message)
    if not kind or (wanted and kind != wanted):
        return None
    stamp = message.get("ts") if isinstance(message.get("ts"), str) and message["ts"] else ""
    when = stamp or fallback
    if (since and when[:10] < since) or (until and when[:10] > until):
        return None
    text = _content(message)
    score = 1
    if words:
        tokens = _tokens(_searched(message, text, wanted))
        counts = [sum(1 for token in tokens if token.startswith(word)) for word in words]
        if not all(counts):
            return None
        score = sum(counts)
    hit = {
        "conversation": conversation["id"],
        "title": conversation["titre"],
        "project": conversation["project"] or "",
        "position": row["position"],
        "type": kind,
        "date": when,
        "date_source": "message" if stamp else "conversation",
        "source": {"conversation": conversation["id"], "position": row["position"], "machine": _machine(conversation)},
        "text": text[:TEXT_MAX],
        "length": len(text),
        "truncated": len(text) > TEXT_MAX,
        "exact": True,
        "_score": score,
    }
    if kind == "tool_call":
        hit["tool_calls"] = message["tool_calls"]
    return hit


def _machine(conversation) -> str:
    return str(conversation["origine"] or "")


def conversation_ids(*, since: str = "", until: str = "", project: str | None = None) -> set[str]:
    """The conversations with activity in the dates (updated on or after `since`, begun on or before `until`) and of the
    project: the filters of the list of conversations. ValueError for a date that is not one."""
    since, until = _day(since, "since"), _day(until, "until")
    found = set()
    with store.LOCK:
        connection = store.ready()
        for conversation in _candidates(connection, [], project, since, False):
            try:
                created = str(json.loads(conversation["fields"]).get("date") or "")
            except (ValueError, AttributeError):
                created = ""
            if until and (created or str(conversation["maj"]))[:10] > until:
                continue
            found.add(conversation["id"])
    return found
