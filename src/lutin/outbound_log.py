"""The outbound log (S-3, ADR 0057): what left this machine, one entry per send, and the exact text of each.

Two kinds of files under `outbound/` in the data folder:

- `<year>-<month>.jsonl`, append only. A send writes a line BEFORE it leaves (when, where to, for which project, how
  much, the SHA-256 of the exact bytes) and a second one when it ends (how it went, the tokens, the time). The two carry
  the same `id` and are read as one entry: a send cut by a crash stays visible, as one that never ended;
- `payloads/<id>.json.gz`, the exact text that left, secrets already masked. Pictures are replaced by their size and
  their fingerprint. The person can delete these texts and keep the lines. They are kept PAYLOAD_DAYS days, within
  PAYLOADS_MAX bytes: the oldest go first.

The searches of the web keep the log 2.2 gave them (`outbound.record`); `entries` reads both. This log holds what the
person wrote: it is neither in the backup nor in an export of a project.
"""

import gzip
import hashlib
import json
import re
import secrets
import threading
import time
from pathlib import Path

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

LOCK = threading.Lock()
PAYLOAD_DAYS = 90
PAYLOADS_MAX = 200_000_000
MODEL, SEARCH, CONNECTOR, NOTIFICATION = "model", "search", "connector", "notification"
PAGE, EXTENSION, AGENT = "page", "extension", "agent"  # AGENT: a coding program of another maker, one line per run
KINDS = (MODEL, SEARCH, CONNECTOR, NOTIFICATION, PAGE, EXTENSION, AGENT)
UNFINISHED, DONE, FAILED, STOPPED = "unfinished", "done", "failed", "stopped"
_MONTH = re.compile(r"^\d{4}-\d{2}\.jsonl$")
_IDENT = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{8}$")
_DATA_URL = re.compile(r"^data:[\w/+.\-]+;base64,")


def folder() -> Path:
    """Where the log is kept."""
    return _m.DATA / "outbound"


def _payloads() -> Path:
    return folder() / "payloads"


def _append(line: dict) -> None:
    text = json.dumps(line, ensure_ascii=False)
    with LOCK:
        folder().mkdir(parents=True, exist_ok=True)
        with open(folder() / time.strftime("%Y-%m.jsonl"), "a", encoding="utf-8") as f:
            f.write(text + "\n")


def _new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(4)


def without_pictures(value):
    """The same request with each picture replaced by its size and its fingerprint."""
    if isinstance(value, dict):
        return {
            key: [_picture(item) for item in inner]
            if key == "images" and isinstance(inner, list)
            else without_pictures(inner)
            for key, inner in value.items()
        }
    if isinstance(value, list):
        return [without_pictures(item) for item in value]
    return _picture(value) if isinstance(value, str) and _DATA_URL.match(value) else value


def _picture(text):
    return f"[picture: {len(str(text))} characters, sha256 {hashlib.sha256(str(text).encode()).hexdigest()}]"


def begin(fields: dict, wire: dict) -> str:
    """Write the first line of a send and keep its text, except that of a temporary chat, which is written nowhere. `wire` is the JSON
    body as it is about to leave. Returns the id.

    Raises OSError when it cannot be written: what cannot be logged is not sent."""
    from . import storage

    ident = _new_id()
    data = json.dumps(wire).encode("utf-8")  # as the engines encode it: the fingerprint is the one of the bytes sent
    _payloads().mkdir(parents=True, exist_ok=True)
    if not storage.is_temporary(fields.get("conversation")):
        kept = json.dumps(without_pictures(wire), ensure_ascii=False, indent=1).encode("utf-8")
        (_payloads() / (ident + ".json.gz")).write_bytes(gzip.compress(kept))
    _append(
        {
            "id": ident,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "kind": MODEL,
            **fields,
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        }
    )
    _prune()
    return ident


def end(ident: str, status: str, seconds: float, tokens_in: int = 0, tokens_out: int = 0, cost=None) -> None:
    """Write how a send ended, and what it cost in dollars when it was billed. Never raises: the answer is already there."""
    try:
        _append(
            {
                "id": ident,
                "status": status,
                "seconds": round(seconds, 2),
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                **({} if cost is None else {"cost": round(cost, 6)}),
            }
        )
    except (OSError, ValueError):
        pass


def note(kind: str, *, service: str, address: str, detail: str = "", ok: bool = True, **fields) -> None:
    """One line for a send that is not a request to a model (a connector, a notification, a page, an extension), unless
    `address` is on this machine, or the strict offline mode refused it: nothing left. Never raises: a failing log must
    not prevent the action."""
    from . import locality, offline, secret_detector

    place = offline.place_of(address)
    if place == locality.THIS_MACHINE or (place == locality.INTERNET and not ok and offline.is_active()):
        return
    try:
        _append(
            {
                "id": _new_id(),
                "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "kind": kind,
                "service": str(service)[:200],
                "place": place,
                "host": locality.host_of(address),
                "detail": secret_detector.redact(str(detail))[:300],
                "status": DONE if ok else FAILED,
                **fields,
            }
        )
    except (OSError, ValueError):
        pass


def _prune() -> None:
    """Delete the oldest texts beyond PAYLOAD_DAYS or PAYLOADS_MAX. The lines stay."""
    try:
        files = sorted(((f.stat(), f) for f in _payloads().glob("*.json.gz")), key=lambda item: -item[0].st_mtime)
        total, limit = 0, time.time() - PAYLOAD_DAYS * 86400
        for stat, file in files:
            total += stat.st_size
            if total > PAYLOADS_MAX or stat.st_mtime < limit:
                file.unlink(missing_ok=True)
    except OSError:
        pass


def _months() -> list[Path]:
    """The files of the log, the most recent month first."""
    try:
        return sorted((f for f in folder().iterdir() if _MONTH.match(f.name)), reverse=True)
    except OSError:
        return []


def _lines(file: Path):
    """The readable lines of a month, the last one first."""
    try:
        text = file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    for line in reversed(text.splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict) and isinstance(value.get("id"), str):
            yield value


def _searches() -> list[dict]:
    """The searches of the web, from the log 2.2 gave them, in the shape of this one."""
    from . import locality, outbound

    return [
        {
            "id": "",
            "at": str(entry.get("quand", "")).replace(" ", "T"),
            "kind": SEARCH,
            "service": str(entry.get("service", "")),
            "place": locality.INTERNET,
            "detail": str(entry.get("requete", "")),
            "removed": [str(item) for item in entry.get("retire") or []],
            "status": DONE if entry.get("ok") else FAILED,
        }
        for entry in outbound.read(outbound.MAX_ENTRIES)
    ]


def entries(limit: int = 200, project: str | None = None, kind: str = "", place: str = "") -> list[dict]:
    """The latest sends, most recent first, those of a project, a kind or a place only when asked. `text` says whether
    the exact text is still kept."""
    found, ends = [], {}
    for file in _months():
        for line in _lines(file):
            if "at" not in line:
                ends.setdefault(line["id"], line)
                continue
            entry = {"status": UNFINISHED, **line, **ends.pop(line["id"], {})}
            if _wanted(entry, project, kind, place):
                found.append(entry)
                if len(found) >= limit:
                    break
        if len(found) >= limit:
            break
    found += [entry for entry in _searches() if _wanted(entry, project, kind, place)]
    found.sort(key=lambda entry: entry["at"][:19], reverse=True)
    kept = {f.name.removesuffix(".json.gz") for f in _payloads().glob("*.json.gz")} if _payloads().is_dir() else set()
    return [dict(entry, text=entry["id"] in kept) for entry in found[:limit]]


def _wanted(entry, project, kind, place):
    return (
        (project is None or entry.get("project") == project)
        and (not kind or entry.get("kind") == kind)
        and (not place or entry.get("place") == place)
    )


def payload(ident: str) -> str | None:
    """The exact text of a send, or None when it is unknown or deleted."""
    if not _IDENT.match(str(ident)):
        return None
    try:
        return gzip.decompress((_payloads() / (ident + ".json.gz")).read_bytes()).decode("utf-8")
    except (OSError, ValueError, EOFError):
        return None


def delete_texts() -> int:
    """Delete the texts that left, keep the lines. Returns how many were deleted."""
    from . import storage

    count = 0
    for file in list(_payloads().glob("*.json.gz")) if _payloads().is_dir() else []:
        try:
            storage.delete_file(file)
            count += 1
        except OSError:
            continue
    return count


def clear() -> None:
    """Delete the whole log: the texts, the lines and the searches."""
    from . import outbound

    delete_texts()
    with LOCK:
        for file in _months():
            try:
                file.unlink(missing_ok=True)
            except OSError:
                continue
    outbound.clear()
