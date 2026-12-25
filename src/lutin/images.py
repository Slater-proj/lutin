"""Images attached to a message (screenshots, photos) for the models that can see.

The bytes are kept in donnees/images/ under a name taken from their content (the same image sent twice exists only
once). The conversation only keeps that name. Nothing is sent anywhere but to the local model. The type is recognised
from the content, never from the file name or from the header sent by the page.
"""

import base64
import hashlib
import re
import secrets
import time

from .i18n import counted
from .i18n import t as _t
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

MAX_SIZE = 8 * 1024 * 1024  # bytes per image
PER_MESSAGE = 4
# images are sent back to the model only for the last messages: older ones would weigh on every answer for nothing
RECENT = 6
RE_ID = re.compile(r"^[0-9a-f]{20}\.(png|jpg|gif|webp)$")
TYPES = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}


def folder():
    """The folder holding the image files."""
    return _m.DATA / "images"


def type_of(data):
    """Return the extension recognised from the first bytes, or None."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def save(data):
    """Store the image bytes and return their identifier (a hash of the content plus the extension).

    Raises ValueError when the image is empty, too big or of an unsupported type.
    """
    if not data:
        raise ValueError(_t("Image vide."))
    if len(data) > MAX_SIZE:
        raise ValueError(_t("Image trop grosse ({} Mo au plus).").format(MAX_SIZE // (1024 * 1024)))
    ext = type_of(data)
    if ext is None:
        raise ValueError(_t("Format d'image non géré : PNG, JPEG, GIF ou WebP."))
    ident = hashlib.sha256(data).hexdigest()[:20] + "." + ext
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
    return ident


def path_of(ident):
    """The file of an image identifier. Raises ValueError when the identifier is malformed or the file is missing."""
    if not RE_ID.match(str(ident or "")):
        raise ValueError(_t("Image inconnue."))
    f = folder() / ident
    if not f.is_file():
        raise ValueError(_t("Image inconnue."))
    return f


def read_image(ident):
    """Return (bytes, MIME type)."""
    f = path_of(ident)
    return f.read_bytes(), TYPES[f.suffix[1:]]


def check_list(ids):
    """Check a list of image identifiers: at most PER_MESSAGE, each one existing. Return them as strings, or raise
    ValueError.
    """
    ids = [str(i) for i in (ids or [])]
    if len(ids) > PER_MESSAGE:
        raise ValueError(_t("{} images au plus par message.").format(PER_MESSAGE))
    for i in ids:
        path_of(i)
    return ids


# mark set by the agent on the message of the current request: removed here, Ollama does not receive it
CURRENT = "demande_en_cours"


def for_model(messages, sees=True):
    """Return a copy of the messages where the last messages' image identifiers become base64 (what Ollama expects).

    Older images are removed, with a note in the text: the model knows they existed. The images of the current request
    (the message marked `CURRENT`) are always sent: before, three tool calls in the same request pushed them out of the
    last messages.
    """
    out = []
    mark = next((n for n, m in enumerate(messages) if m.get(CURRENT)), len(messages))
    recent_start = max(0, min(len(messages) - RECENT, mark))
    for n, m in enumerate(messages):
        if m.get(CURRENT):
            m = {k: v for k, v in m.items() if k != CURRENT}
        ids = m.get("images")
        if not ids:
            out.append(m)
            continue
        m = dict(m)
        if n >= recent_start and sees:
            encoded = []
            for i in ids:
                try:
                    encoded.append(base64.b64encode(path_of(i).read_bytes()).decode("ascii"))
                except (OSError, ValueError):
                    pass  # file purged: go on without it
            m["images"] = encoded
            if not encoded:
                m.pop("images")
        else:
            m.pop("images")
            m["content"] = (m.get("content") or "") + counted("\n[{} image(s) jointe(s), non visible(s) ici]").format(
                len(ids)
            )
        out.append(m)
    return out


def referenced():
    """Return the identifiers cited by at least one conversation."""
    from . import answer_versions, store

    seen = set()
    for c in store.every():
        for m in answer_versions.every_message(c):
            seen.update(m.get("images") or [])
            seen.update(m.get("medias") or [])
    return seen


def clean(age_days=2):
    """Delete the images that no conversation cites any more, after a delay (time to send the message).

    Return the number deleted.
    """
    if not folder().is_dir():
        return 0
    kept, limit, count = referenced(), time.time() - age_days * 86400, 0
    for f in folder().iterdir():
        try:
            if f.name not in kept and f.stat().st_mtime < limit:
                f.unlink()
                count += 1
        except OSError:
            pass
    return count
