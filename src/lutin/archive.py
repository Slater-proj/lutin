"""Archive of a conversation: the messages that the automatic summary removes from the conversation.

The summary keeps the essentials but loses details. So that nothing is lost for good, the removed messages are kept in
donnees/archives/<identifier>.jsonl. The "rappeler" tool finds them by keyword (see recall.py). The archive disappears
with its conversation, and orphan archives are cleaned up.
"""

import json
import re

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

RE_ID = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
MAX_SIZE = 20_000_000  # past this size the archive is no longer grown (the conversation itself goes on)


def folder():
    """The folder holding the archives, one <identifier>.jsonl file per conversation."""
    return _m.DATA / "archives"


def path_of(ident):
    """The archive file of a conversation. Raises ValueError for an identifier that is not well formed."""
    if not RE_ID.match(str(ident or "")):
        raise ValueError("Conversation inconnue.")
    return folder() / (str(ident) + ".jsonl")


def add(ident, messages):
    """Add messages to the archive. Return the number of messages kept.

    Returns 0 when the archive is full or unreadable: a conversation is never blocked by its archive.
    A temporary chat has no archive (it keeps nothing on disk): 0.
    """
    from . import storage

    if storage.is_temporary(ident):
        return 0
    from . import turn_secrets

    lines = []
    # masked as one batch: a bare copy of a key in a removed answer goes with the result it came from (ADR 0037)
    for m in turn_secrets.mask(list(messages)):
        role, content = m.get("role"), (m.get("content") or "").strip()
        if role not in ("user", "assistant", "tool") or not content:
            continue
        lines.append(
            json.dumps({"role": role, "content": content[: 1500 if role == "tool" else 20000]}, ensure_ascii=False)
        )
    if not lines:
        return 0
    try:
        f = path_of(ident)
        if f.is_file() and f.stat().st_size > MAX_SIZE:
            return 0
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "a", encoding="utf-8", newline="\n") as out:
            out.write("\n".join(lines) + "\n")
        return len(lines)
    except (OSError, ValueError) as error:
        _m.log_event(f"Archive non écrite (conversation {ident}) : {error!r}")
        return 0


# characters of one tool result kept in full: a result cut to fit the window is kept whole here (ADR 0019, decision 5)
RESULT_MAX = 200_000


def add_result(ident, tool_name, text):
    """Keep the full text of a tool result that was cut to fit the window, so that « rappeler » with ici=true finds the
    part the model did not see.

    Written in the same file as the archived messages, under its own role: `text_of` does not read it. Return True when
    written.
    """
    from . import turn_secrets

    text = turn_secrets.mask(str(text or "").strip())  # a secret seen in a turn is never written (ADR 0037)
    if not text:
        return False
    try:
        f = path_of(ident)
        if f.is_file() and f.stat().st_size > MAX_SIZE:
            return False
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "a", encoding="utf-8", newline="\n") as out:
            out.write(
                json.dumps(
                    {"role": "result", "tool_name": str(tool_name or ""), "content": text[:RESULT_MAX]},
                    ensure_ascii=False,
                )
                + "\n"
            )
        return True
    except (OSError, ValueError) as error:
        _m.log_event(f"Archive non écrite (conversation {ident}) : {error!r}")
        return False


def results_of(ident, strict=False):
    """Return the full tool results kept by `add_result`, oldest first, each as (tool name, text).

    strict: an archive that exists but cannot be read raises OSError instead of looking empty (as `text_of` does).
    """
    try:
        raw = path_of(ident).read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, ValueError):
        return []
    except OSError:
        if strict:
            raise
        return []
    out = []
    for line in raw.splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if isinstance(m, dict) and m.get("role") == "result" and m.get("content"):
            out.append((str(m.get("tool_name") or ""), str(m["content"])))
    return out


def messages_of(ident, strict=False):
    """Return the archived messages as [(role, content)], the oldest first.

    Tools are left out: their output would only blur the search.

    strict: an archive that exists but cannot be read (held for a moment by another program on Windows) raises OSError
    instead of looking empty, so that the recall index does not keep an incomplete index in its cache.
    """
    try:
        f = path_of(ident)
        raw = f.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return []
    except ValueError:
        return []
    except OSError:
        if strict:
            raise
        return []
    out = []
    for line in raw.splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("role") in ("user", "assistant") and m.get("content"):
            out.append((m["role"], m["content"]))
    return out


def text_of(ident, strict=False):
    """Return the archived messages as readable text ("[moi] …", "[assistant] …"); `strict` as in `messages_of`."""
    return "\n\n".join(
        "[{}] {}".format("moi" if role == "user" else "assistant", content)
        for role, content in messages_of(ident, strict)
    )


def remove(ident):
    """Delete the archive of a conversation. Return True when a file was there."""
    try:
        f = path_of(ident)
    except ValueError:
        return False
    from . import storage

    try:
        storage.delete_file(f)
    except FileNotFoundError:
        return False
    return True


def clean_orphans(existing_ids):
    """Delete the archives whose conversation no longer exists. Return the number deleted."""
    count = 0
    try:
        for f in folder().glob("*.jsonl"):
            if f.stem not in existing_ids:
                f.unlink(missing_ok=True)
                count += 1
    except OSError:
        pass
    return count
