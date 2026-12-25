"""Attachments that are not images: documents (PDF, Word, LibreOffice, PowerPoint, Excel, HTML) and text files (notes,
code, CSV tables, JSON, logs...).

The file is kept in donnees/pieces/ under a name taken from its content. Its text is extracted ONCE, when it is sent: an
unreadable PDF is reported at once, not in the middle of an answer. The conversation only keeps the name and the
identifier. When an answer is asked from the model, the text of the attachments of the last messages is added to the
user's message, within a share of the context window (the rest is cut, with a note). Nothing is executed: the documents
are only read.
"""

import hashlib
import re
import secrets
import time
from pathlib import Path

from . import text_extraction
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

MAX_SIZE = 20 * 1024 * 1024
PER_MESSAGE = 5
# the text of attachments is sent back to the model only for the last messages: older ones would weigh on every answer
# for nothing
RECENT = 6
CONTEXT_SHARE = 0.5  # at most half of the context window for the attachments of one request
CHARS_PER_TOKEN = 3
MIN_PART = 2000  # each attachment keeps at least this beginning, even when there are many
TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".rst",
    ".csv",
    ".tsv",
    ".json",
    ".jsonl",
    ".xml",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".conf",
    ".log",
    ".srt",
    ".vtt",
    ".tex",
    ".py",
    ".js",
    ".mjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".css",
    ".scss",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".cs",
    ".java",
    ".kt",
    ".go",
    ".rs",
    ".rb",
    ".php",
    ".sh",
    ".bat",
    ".cmd",
    ".ps1",
    ".sql",
    ".r",
    ".lua",
    ".swift",
}
RE_ID = re.compile(r"^[0-9a-f]{20}\.[a-z0-9]{1,8}$")


def folder():
    """The folder holding the attachment files and their cached texts."""
    return _m.DATA / "pieces"


def clean_name(name):
    """Return the displayed name: no path, no control character, 120 characters at most."""
    name = re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).replace("\\", "/").rsplit("/", 1)[-1].strip()
    return name[:120] or _t("fichier")


def decode(data):
    """Return the text of a text file, or None when it is binary (null bytes, or too many control characters)."""
    if b"\x00" in data[:8192]:
        return None
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        controls = sum(1 for c in text[:8192] if ord(c) < 32 and c not in "\n\r\t\f")
        return text if controls < 8 else None
    return None


def extension_of(name, data):
    """Return the extension kept for the file, or None when it is neither a known document nor text."""
    ext = Path(name).suffix.lower()
    if ext in text_extraction.FORMATS or ext in TEXT_EXTENSIONS:
        return ext
    return ".txt" if decode(data) is not None else None


def file_text(path, ext):
    """Return the text of a stored file: decoded for text types, extracted for documents."""
    if ext in TEXT_EXTENSIONS or ext == ".txt":
        text = decode(Path(path).read_bytes())
        if text is None:
            raise text_extraction.ExtractionError(_t("Ce fichier n'est pas du texte lisible."))
        return text.strip()
    return text_extraction.extract_text(path)


def save(data, name):
    """Store an attachment and return (identifier, displayed name, number of characters).

    Raises ValueError when the file is empty, too big, of an unknown format or unreadable.
    """
    if not data:
        raise ValueError(_t("Fichier vide."))
    if len(data) > MAX_SIZE:
        raise ValueError(_t("Fichier trop gros ({} Mo au plus).").format(MAX_SIZE // (1024 * 1024)))
    name = clean_name(name)
    ext = extension_of(name, data)
    if ext is None:
        raise ValueError(
            _t(
                "Format non géré : « {} ». Joins un PDF, un document Word, LibreOffice, PowerPoint ou Excel, une page HTML, une image, ou un fichier texte."
            ).format(Path(name).suffix or name)
        )
    ident = hashlib.sha256(data).hexdigest()[:20] + ext
    f = folder() / ident
    if not f.is_file():
        folder().mkdir(parents=True, exist_ok=True)
        # a name of its own: two uploads of the same file at the same time used to share one name
        tmp = f.with_name(f"{f.name}.{secrets.token_hex(4)}.tmp")
        try:
            tmp.write_bytes(data)
            tmp.replace(f)
        except OSError:
            # the other upload wrote it (same content, same name): nothing left to do
            if not f.is_file():
                raise
        finally:
            tmp.unlink(missing_ok=True)
    try:
        text = read_text(ident)
    except text_extraction.ExtractionError as error:
        f.unlink(missing_ok=True)
        (folder() / (ident + ".texte")).unlink(missing_ok=True)
        raise ValueError(str(error)) from error
    if not text.strip():
        f.unlink(missing_ok=True)
        (folder() / (ident + ".texte")).unlink(missing_ok=True)
        raise ValueError(_t("Aucun texte lisible dans « {} » (un PDF scanné ne contient que des images).").format(name))
    return ident, name, len(text)


def path_of(ident):
    """The file of an attachment identifier.

    Raises ValueError when the identifier is malformed or the file is missing.
    """
    if not RE_ID.match(str(ident or "")):
        raise ValueError(_t("Fichier joint inconnu."))
    f = folder() / ident
    if not f.is_file():
        raise ValueError(_t("Fichier joint inconnu."))
    return f


def _extract_when_readable(f, attempts=40):
    """Read the text of a file, retrying for a moment when it is locked.

    On Windows, reading a file that another upload of the same content has just replaced raises PermissionError for a
    moment: we read again a little later (same rule as storage.lire_json; see tests/test_produced_files.py, duplicate upload).
    """
    for _ in range(attempts):
        try:
            return file_text(f, f.suffix.lower())
        except PermissionError:
            time.sleep(0.05)
    return file_text(f, f.suffix.lower())


def read_text(ident):
    """Return the text extracted from the attachment: extracted once, then kept next to it."""
    f = path_of(ident)
    cache = folder() / (ident + ".texte")
    try:
        if cache.is_file() and cache.stat().st_mtime >= f.stat().st_mtime:
            return cache.read_text(encoding="utf-8")
    except OSError:
        pass
    text = _extract_when_readable(f)
    # written beside, then put in place in one step: a second send of the same file reading the copy meanwhile gets
    # nothing (and extracts the text itself) or the whole text, never an empty file it would call unreadable
    from .config import replace_retrying

    tmp = cache.with_name(f"{cache.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        replace_retrying(tmp, cache)
    except OSError:
        pass
    finally:
        tmp.unlink(missing_ok=True)
    return text


def check_list(pieces):
    """Return a cleaned list of [{id, nom}] (at most PER_MESSAGE).

    Raise ValueError when an attachment does not exist.
    """
    out = []
    for p in pieces or []:
        if not isinstance(p, dict):
            raise ValueError(_t("Fichier joint inconnu."))
        path_of(p.get("id"))
        out.append({"id": p["id"], "nom": clean_name(p.get("nom"))})
    if len(out) > PER_MESSAGE:
        raise ValueError(_t("{} fichiers au plus par message.").format(PER_MESSAGE))
    return out


def character_budget(num_ctx):
    """How many characters of attachment text fit in a request, from the context window size."""
    return int(num_ctx * CONTEXT_SHARE * CHARS_PER_TOKEN)


def for_model(messages, budget, depuis=None):
    """Return a copy of the messages where the text of the attachments of the last messages is added to the user's
    message.

    `budget` caps the characters for all the attachments. Older attachments are only named. The content stored in the
    conversation is never changed. `depuis` is the index of the current request, whose attachments are always replayed:
    before, three tool calls in the same request pushed them out of the last messages and the model lost the file in the
    middle of its work.
    """
    start = len(messages) - RECENT if depuis is None else min(len(messages) - RECENT, depuis)
    recent = [n for n, m in enumerate(messages) if m.get("pieces") and n >= start]
    part = max(MIN_PART, budget // max(1, sum(len(messages[n]["pieces"]) for n in recent)))
    out = []
    for n, m in enumerate(messages):
        if not m.get("pieces"):
            out.append(m)
            continue
        m = dict(m)
        blocks = []
        for p in m.pop("pieces"):
            if n in recent:
                try:
                    text = read_text(p["id"])
                except (ValueError, text_extraction.ExtractionError, OSError):
                    blocks.append(_t("[Fichier joint « {} » : devenu illisible]").format(p.get("nom", "")))
                    continue
                cut = len(text) - part
                if cut > 0:
                    text = text[:part] + _t(
                        "\n[… {} caractères coupés : le fichier est plus long que la place disponible]"
                    ).format(cut)
                blocks.append(
                    _t("--- Fichier joint : {} ---\n{}\n--- Fin de {} ---").format(
                        p.get("nom", ""), text, p.get("nom", "")
                    )
                )
            else:
                blocks.append(_t("[Fichier joint « {} » : non rejoué ici]").format(p.get("nom", "")))
        m["content"] = (m.get("content") or "") + "\n\n" + "\n\n".join(blocks)
        out.append(m)
    return out


def referenced():
    """Return the identifiers cited by at least one conversation."""
    from . import answer_versions, store

    seen = set()
    for c in store.every():
        for m in answer_versions.every_message(c):
            seen.update(p.get("id") for p in (m.get("pieces") or []) if isinstance(p, dict))
    return seen


def clean(age_days=2):
    """Delete the attachments that no conversation cites any more, after a delay. Return the number of files deleted."""
    if not folder().is_dir():
        return 0
    kept, limit, count = referenced(), time.time() - age_days * 86400, 0
    for f in folder().iterdir():
        base = (
            f.name[: -len(".texte")]
            if f.name.endswith(".texte")
            else (f.name[: -len(".tmp")] if f.name.endswith(".tmp") else f.name)
        )
        try:
            if base not in kept and f.stat().st_mtime < limit:
                f.unlink()
                count += 1
        except OSError:
            pass
    return count
