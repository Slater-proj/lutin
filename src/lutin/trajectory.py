"""Export the turns of a conversation as a trajectory for evaluations (V2 LEARNING-015, ADR 0027, QUALITY-002).

A trajectory is what an evaluation reads: the conversation as saved (the person's requests, the model's answers, its tool
calls and their results) and the events of its turns as the store kept them. It has the shape of a recording of
`tests/eval/recorder.py` (`format`, `task`, `requests`, `tools`, `approvals`, `events`, `saved`; the first three empty,
a past conversation has no request bodies), with the same placeholders (`<CONV>`, `<ID>`, `<TIME>`), plus `turns`, one
line per request. The recorder itself lives in the tests and is not shipped: its shape is the contract, its code is not
imported.

Four rules, each of them tested:
- **Explicit consent.** Nothing is exported unless the caller says `consent=True` (the route asks the person for the
  flag). Exporting is never automatic and never a side effect of anything.
- **Anonymised and without secrets.** Secrets go first (the shared detector, `secret_detector.redact`); then the work
  folder, the data folder, the home folder, the temporary folder and any other path, the names of the user and of the
  machines (this one and the paired ones), e-mail addresses, IP addresses, long numbers (nine digits or more: phone,
  card, account) and long mixed tokens. Then a last pass looks for what must not be there: a leftover of the identity
  of this machine or a secret refuses the export, and nothing is written.
- **Local only.** The file is written in `trajectories/` of the data folder. This module imports nothing that
  reaches a network (a test reads its imports); there is no route that sends or downloads it.
- **Deletable.** The person lists the exported files and deletes one or all; nothing else is touched in the folder.
  Deleting a conversation deletes its exports too: the name of an export carries the digest of the conversation it
  came from (`digest`), so the link needs no other record, survives a restart and also covers the older exports.

Images are not exported (only their count). A conversation that gives more than `MAX_BYTES` is refused.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import platform
import re
import socket
import tempfile
from datetime import datetime
from pathlib import Path

from . import app_context as _context
from . import secret_detector
from .core_proxy import lazy_core as _m
from .i18n import t as _t

FORMAT = 1  # the format of tests/eval/recorder.py
FOLDER = "trajectories"
NAME = re.compile(r"^trajectory-[0-9a-f]{12}-\d{8}-\d{6}(?:-\d+)?\.json$")
MAX_BYTES = 20_000_000
KEPT = ("role", "content", "tool_calls", "tool_name", "reflexion")
# a name this common is a word, not an identity: it is never replaced as a word (a path that holds it goes whole)
COMMON_NAMES = frozenset({"root", "user", "users", "admin", "administrator", "guest", "default", "public", "lutin"})

_TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)?")
# The pattern of `outbound`, written again: this module imports nothing that reaches a network.
_EMAIL = re.compile(r"(?:(?<![\w.+\-])[\w.+\-]+|(?<=[\w\-])[.+][\w.+\-]{0,255})@[\w\-]+(?:\.[\w\-]+)+")
_IP = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
_NUMBER = re.compile(r"(?<![\w.])(?:\d{9,}|(?:\d{3,4}[ \-]){2,4}\d{2,4})(?![\w])")
_TOKEN = re.compile(r"(?<![\w\-])(?=[\w\-]*\d)(?=[\w\-]*[A-Za-z])[\w\-]{32,}(?![\w\-])")
_UNC = re.compile(r"\\\\[\w.$\-]+\\[^\s\"'`<>|*?)\]]+")
_WINDOWS = re.compile(r"(?<![\w<])[A-Za-z]:[\\/][^\s\"'`<>|*?)\]]+")
_POSIX = re.compile(r"(?<![\w:/.<>~\-])/(?:[\w.\-@+]+/)+[\w.\-@+]+")
_HOME_RELATIVE = re.compile(r"(?<![\w])~[\\/][^\s\"'`<>|*?)\]]*")
_AFTER_ROOT = re.compile(r"(<(?:WORKDIR|DATA|HOME|TEMP)>)((?:[\\/][^\s\"'`<>|*?)\]]*)?)")


class ConsentRequired(ValueError):
    """The export was asked without the explicit consent."""


class Refused(ValueError):
    """The export cannot be made (`code`: leak, secret, too_big)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def folder() -> Path:
    return Path(_m.DATA) / FOLDER


def identity() -> dict:
    """What identifies this machine and its person: `roots` ([(path, placeholder)], the longest first), `users` and
    `machines` (names). Read from the system; the tests give their own."""
    roots: list = []
    for path, placeholder in (
        (_context.root(), "<WORKDIR>"),
        (_m.DATA, "<DATA>"),
        (Path.home(), "<HOME>"),
        (tempfile.gettempdir(), "<TEMP>"),
    ):
        try:
            roots.append((str(path), placeholder))
            roots.append((str(Path(path).resolve()), placeholder))
        except (OSError, RuntimeError):
            pass
    users = {Path.home().name, os.environ.get("USERNAME", ""), os.environ.get("USER", "")}
    try:
        users.add(getpass.getuser())
    except Exception:  # noqa: BLE001 — no user name on this system: nothing to hide
        pass
    machines = {socket.gethostname(), platform.node()}
    from . import storage

    paired = storage.read_json(Path(_m.DATA) / "machines.json", [])  # the names and addresses of the paired machines
    for entry in paired if isinstance(paired, list) else []:
        if isinstance(entry, dict):
            machines.add(str(entry.get("nom", "")))
            host = re.match(r"\w+://([^/:\s]+)", str(entry.get("adresse", "")))
            machines.add(host.group(1) if host else "")
    return {"roots": roots, "users": sorted(users), "machines": sorted(machines)}


def digest(conversation_id: str) -> str:
    """The twelve hexadecimal characters that stand for a conversation in the name of its exports (a one-way digest of
    its identifier: the exported file never says which conversation it is)."""
    return hashlib.sha256(str(conversation_id or "").encode("utf-8")).hexdigest()[:12]


def _forms(path: str) -> set:
    """A path as it may be written: native, with `/`, with `\\\\` (inside a JSON text)."""
    path = path.rstrip("\\/")
    return {path, path.replace("\\", "/"), path.replace("/", "\\"), path.replace("\\", "\\\\")} - {""}


def _names(names) -> list:
    """The names to replace as words: three letters at least, the common ones never."""
    kept = {name.strip() for name in names if len(name.strip()) >= 3}
    return sorted((name for name in kept if name.lower() not in COMMON_NAMES), key=lambda name: (-len(name), name))


def _word(name: str) -> re.Pattern:
    return re.compile(r"(?<![\w])" + re.escape(name) + r"(?![\w])", re.I)


class Anonymiser:
    """Replaces what identifies a person, a machine or a secret, and counts what it did (never what it found)."""

    def __init__(self, who: dict, conversation: str = ""):
        self.counts: dict = {}
        self.conversation = conversation
        self._roots = sorted(
            {(form, placeholder) for path, placeholder in who["roots"] for form in _forms(path)},
            key=lambda item: -len(item[0]),
        )
        self._users = [_word(name) for name in _names(who["users"])]
        self._machines = [_word(name) for name in _names(who["machines"])]

    def _count(self, kind: str, found: int) -> None:
        if found:
            self.counts[kind] = self.counts.get(kind, 0) + found

    def _sub(self, kind: str, pattern: re.Pattern, replacement, text: str) -> str:
        text, found = pattern.subn(replacement, text)
        self._count(kind, found)
        return text

    def text(self, text: str) -> str:
        found = secret_detector.find(text)
        if found:
            self._count("secrets", len(found))
            text = secret_detector.redact(text)
        for form, placeholder in self._roots:
            text, replaced = re.subn(re.escape(form), placeholder, text, flags=re.I)
            self._count("paths", replaced)
        text = _AFTER_ROOT.sub(lambda m: m.group(1) + re.sub(r"[\\/]+", "/", m.group(2)), text)
        for pattern in (_UNC, _WINDOWS, _POSIX):
            text = self._sub(
                "paths", pattern, lambda m: "<PATH>/" + re.split(r"[\\/]", m.group(0).rstrip("\\/"))[-1], text
            )
        text = self._sub("paths", _HOME_RELATIVE, lambda m: "<HOME>/" + m.group(0)[2:].replace("\\", "/"), text)
        text = _TIMESTAMP.sub("<TIME>", text)
        text = self._sub("emails", _EMAIL, "<EMAIL>", text)
        text = self._sub("addresses", _IP, "<IP>", text)
        text = self._sub("numbers", _NUMBER, "<NUMBER>", text)
        text = self._sub("tokens", _TOKEN, "<TOKEN>", text)
        for pattern in self._machines:
            text = self._sub("machines", pattern, "<MACHINE>", text)
        for pattern in self._users:
            text = self._sub("names", pattern, "<USER>", text)
        if self.conversation:
            for form in dict.fromkeys((self.conversation, self.conversation[-6:])):  # the whole id first
                text = text.replace(form, "<CONV>")
        return text

    def value(self, value, key: str | None = None):
        if isinstance(value, dict):
            return {str(k): self.value(v, str(k)) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.value(item) for item in value]
        if isinstance(value, str):
            if key in ("id", "correlation", "task") and value:
                return "<ID>"
            return self.text(value)
        return value


def leaks(data: str, who: dict) -> list:
    """What of this machine's identity is still in `data`, by kind (never the value): the paths, the names of the user and
    of the machines."""
    found = []
    lowered = data.lower()
    if any(form.lower() in lowered for path, _ in who["roots"] for form in _forms(path) if len(form) > 3):
        found.append("paths")
    if any(_word(name).search(data) for name in _names(who["machines"])):
        found.append("machines")
    if any(_word(name).search(data) for name in _names(who["users"])):
        found.append("names")
    return found


def _message(anonymiser: Anonymiser, raw: dict) -> dict:
    message = {key: anonymiser.value(raw[key], key) for key in KEPT if key in raw}
    if raw.get("images"):
        message["images"] = len(raw["images"])  # the pictures are not exported
    return message


def _turns(saved: list) -> list:
    """One line per request of the person: the tools called and the last answer."""
    turns: list = []
    for message in saved:
        if message.get("role") == "user":
            turns.append({"request": message.get("content", ""), "tools": [], "answer": "", "messages": 1})
        elif turns:
            turns[-1]["messages"] += 1
            if message.get("role") == "assistant":
                turns[-1]["tools"] += [
                    str((call.get("function") or {}).get("name", "")) for call in message.get("tool_calls") or []
                ]
                if str(message.get("content", "")).strip():
                    turns[-1]["answer"] = message["content"]
    return turns


def build(conversation: dict, stored_events: list, anonymiser: Anonymiser) -> dict:
    """The trajectory of a conversation (the saved messages and the stored events), anonymised."""
    saved = [_message(anonymiser, raw) for raw in conversation.get("messages", []) if isinstance(raw, dict)]
    events = [
        {
            "type": str(event.get("type", "")),
            "seq": event.get("seq"),
            "category": str(event.get("category", "")),
            "duration": event.get("duration"),
            "level": str(event.get("level", "")),
            "workspace": anonymiser.text(str(event.get("workspace", ""))),
            "task": "<ID>" if event.get("task") else "",
            "correlation": "<ID>" if event.get("correlation") else "",
            "payload": anonymiser.value(event.get("payload") or {}),
        }
        for event in stored_events
    ]
    stamp = digest(conversation.get("id", ""))
    return {
        "format": FORMAT,
        "kind": "trajectory",
        "task": "trajectory-" + stamp,
        "requests": [],
        "tools": {},
        "approvals": [],
        "events": events,
        "saved": saved,
        "turns": _turns(saved),
    }


def _unique_path(stamp: str, now: datetime) -> Path:
    base = f"trajectory-{stamp}-{now:%Y%m%d-%H%M%S}"
    path = folder() / (base + ".json")
    number = 0
    while path.exists():
        number += 1
        path = folder() / f"{base}-{number}.json"
    return path


def export(
    conversation_id: str, *, consent: bool = False, now: datetime | None = None, who: dict | None = None
) -> dict:
    """Writes the trajectory of a conversation of this machine in `trajectories/` and says what it did: `{file, path,
    size, turns, messages, events, removed: {kind: count}}`. Raises ConsentRequired (nothing done), LookupError (no such
    conversation) or Refused (a leftover of identity or a secret, or too big: nothing is written)."""
    from . import storage, traces

    if consent is not True:
        raise ConsentRequired(
            _t(
                "Exporter une conversation écrit sur cette machine un fichier anonymisé pour évaluer Lutin ; il n'est jamais envoyé. Confirme avec « consent »: true."
            )
        )
    if storage.is_temporary(conversation_id):
        raise LookupError(_t("Cette conversation est temporaire : rien n'en est exporté."))
    try:
        conversation = storage.conv_read(conversation_id)
    except ValueError as missing:
        raise LookupError(str(missing)) from missing
    who = who if who is not None else identity()
    anonymiser = Anonymiser(who, conversation_id)
    trajectory = build(conversation, traces.read(conversation_id), anonymiser)
    data = json.dumps(trajectory, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    left = leaks(data, who)
    if left:
        raise Refused(
            "leak",
            _t("L'anonymisation a laissé passer ce qui identifie cette machine ({}) : rien n'est écrit.").format(
                ", ".join(left)
            ),
        )
    if secret_detector.contains(data):
        raise Refused("secret", _t("Un secret est resté dans l'export : rien n'est écrit."))
    encoded = data.encode("utf-8")
    if len(encoded) > MAX_BYTES:
        raise Refused(
            "too_big",
            _t("La conversation est trop grosse pour un export ({} Mo au plus).").format(MAX_BYTES // 1_000_000),
        )
    path = _unique_path(trajectory["task"].removeprefix("trajectory-"), now or datetime.now())
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(encoded)
    storage.replace_file(temporary, path)
    return {
        "file": path.name,
        "path": str(path),
        "size": len(encoded),
        "turns": len(trajectory["turns"]),
        "messages": len(trajectory["saved"]),
        "events": len(trajectory["events"]),
        "removed": dict(sorted(anonymiser.counts.items())),
    }


def listing() -> list[dict]:
    """The exported files, the newest first: `{name, size, created}`."""
    found = []
    try:
        entries = [entry for entry in folder().iterdir() if NAME.match(entry.name) and entry.is_file()]
    except OSError:
        return []
    for entry in entries:
        try:
            info = entry.stat()
        except OSError:
            continue
        found.append(
            {
                "name": entry.name,
                "size": info.st_size,
                "created": datetime.fromtimestamp(info.st_mtime).isoformat(timespec="seconds"),
            }
        )
    return sorted(found, key=lambda item: (item["created"], item["name"]), reverse=True)


def delete(name: str) -> None:
    """Deletes one exported file. LookupError when there is none of that name (a name that is not one of ours never
    reaches the disk)."""
    from . import storage

    if not isinstance(name, str) or not NAME.match(name):
        raise LookupError(_t("Export introuvable."))
    path = folder() / name
    if not path.is_file():
        raise LookupError(_t("Export introuvable."))
    storage.delete_file(path)


def for_conversation(conversation_id: str) -> list[str]:
    """The names of the exported files that came from this conversation, read from the digest in their names."""
    prefix = f"trajectory-{digest(conversation_id)}-"
    return [item["name"] for item in listing() if item["name"].startswith(prefix)]


def delete_for_conversation(conversation_id: str) -> int:
    """Deletes the exports of a conversation that is being deleted (and only those); returns how many. A file that
    cannot be removed is left (the deletion of the conversation goes on) and not counted."""
    count = 0
    for name in for_conversation(conversation_id):
        try:
            delete(name)
            count += 1
        except (LookupError, OSError):
            pass
    return count


def delete_all() -> int:
    """Deletes every exported file (and only those); returns how many."""
    count = 0
    for item in listing():
        try:
            delete(item["name"])
            count += 1
        except LookupError:
            pass
    return count
