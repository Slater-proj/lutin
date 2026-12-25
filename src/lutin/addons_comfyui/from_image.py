"""An image made from another one: a photo attached to the conversation, or an image Lutin just made.

Every workflow delivered with the add-on draws from an empty picture. The same workflow starts from an image once that
empty picture is replaced by the image, encoded, and the sampler told how much it may change. The workflow of the user is
not touched; one of their own that already reads `{image}` (and `{force}`) is filled as it is."""

import secrets
import shutil
import struct
from contextlib import contextmanager
from pathlib import Path

from .. import addons, images
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .common import IDENT

LAST = ("", "derniere", "dernière", "last")
CHANGE = {"leger": 0.35, "léger": 0.35, "moyen": 0.6, "fort": 0.8}  # how much of the image the sampler draws again
STEP = 16  # pixels: the size every family of models accepts


def _name(path):
    return str(path or "").strip().replace("\\", "/").rsplit("/", 1)[-1]


def _in_conversation(conv):
    """The images of the conversation, the most recent first: (identifier, name of the file when Lutin made it)."""
    found = []
    for message in reversed((conv or {}).get("messages") or []):
        files = message.get("medias_fichiers") or {}
        kept = [*(message.get("images") or []), *(message.get("medias") or [])]
        found.extend((ident, _name(files.get(ident))) for ident in reversed(kept))
    return found


def source(asked, ctx):
    """The file of the image to start from: the last one of the conversation, or the one named. Only an image of this
    conversation: a name never opens another file of the disk."""
    files = ctx.get("medias_fichiers") or {}
    made = [(ident, _name(files.get(ident))) for ident in reversed(ctx.get("medias") or [])]
    known = [*made, *_in_conversation(ctx.get("conv"))]
    asked = _name(asked)
    for ident, name in known:
        if asked.lower() in LAST or asked in (ident, name):
            try:
                return images.path_of(ident)
            except ValueError:
                if asked.lower() not in LAST:
                    break
    if not known:
        raise _m.ToolError(
            _t(
                "Il n'y a pas d'image dans cette conversation : l'utilisateur doit en joindre une. Pour en créer une nouvelle, n'écris pas « image »."
            )
        )
    names = [name for _ident, name in known if name]
    raise _m.ToolError(
        _t(
            "Je ne trouve pas l'image « {} » dans cette conversation. Écris « derniere », ou un de ces noms : {}."
        ).format(asked, ", ".join(names[:8]) or "derniere")
    )


def strength(asked):
    """How much changes, from 0.05 (almost nothing) to 1: a word, or a number."""
    if asked in (None, ""):
        return CHANGE["moyen"]
    word = str(asked).strip().lower()
    if word in CHANGE:
        return CHANGE[word]
    try:
        return max(0.05, min(1.0, float(word.replace(",", "."))))
    except ValueError:
        raise _m.ToolError(_t("« changement » : leger, moyen, fort, ou un nombre entre 0.05 et 1.")) from None


def _turned(segment):
    """Does this EXIF segment say that the picture is lying on its side (a phone held upright)?"""
    if segment[:6] != b"Exif\0\0":
        return False
    tiff = segment[6:]
    order = "<" if tiff[:2] == b"II" else ">"
    start = struct.unpack(order + "I", tiff[4:8])[0]
    count = struct.unpack(order + "H", tiff[start : start + 2])[0]
    for at in range(start + 2, start + 2 + 12 * min(count, 200), 12):
        tag, _kind, _number, value = struct.unpack(order + "HHIH", tiff[at : at + 10])
        if tag == 0x0112:
            return value in (5, 6, 7, 8)
    return False


def _jpeg_size(data):
    at, turned = 2, False
    while at + 9 < len(data) and data[at] == 0xFF:
        mark, length = data[at + 1], struct.unpack(">H", data[at + 2 : at + 4])[0]
        if 0xC0 <= mark <= 0xCF and mark not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[at + 5 : at + 9])
            return (height, width) if turned else (width, height)
        if mark == 0xE1:
            try:
                turned = turned or _turned(data[at + 4 : at + 2 + length])
            except struct.error:
                pass  # a damaged note: the picture is taken as it is
        at += 2 + length
    return None


def size_of(data):
    """(width, height) as the image is seen, read in its first bytes. None when they do not say it."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", data[16:24])
        if data[:4] == b"GIF8":
            return struct.unpack("<HH", data[6:10])
        if data[:2] == b"\xff\xd8":
            return _jpeg_size(data)
        if data[8:16] == b"WEBPVP8X":
            return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
        if data[8:16] == b"WEBPVP8 ":
            width, height = struct.unpack("<HH", data[26:30])
            return width & 0x3FFF, height & 0x3FFF
        if data[8:16] == b"WEBPVP8L":
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
    except struct.error:
        pass
    return None


def fitted(size, area):
    """The size to draw: the shape of the image, about as many pixels as the model is used to."""
    if not size or min(size) < 1:
        side = round(area**0.5 / STEP) * STEP
        return side, side
    ratio = max(0.25, min(4.0, size[0] / size[1]))
    width = (area * ratio) ** 0.5
    return tuple(max(STEP, min(4096, round(side / STEP) * STEP)) for side in (width, width / ratio))


def starting_from(workflow, values):
    """The same workflow, which starts from the image `values["image"]` instead of an empty picture. `workflow` is filled."""
    wf = {key: {**node, "inputs": dict(node.get("inputs") or {})} for key, node in workflow.items()}

    def kind(link):
        return str(wf.get(str(link[0]), {}).get("class_type") or "") if isinstance(link, list) and link else ""

    drawn = {
        key: str(node["inputs"]["latent_image"][0])
        for key, node in wf.items()
        if "denoise" in node["inputs"]
        and kind(node["inputs"].get("latent_image")).startswith("Empty")
        and "Latent" in kind(node["inputs"]["latent_image"])
    }
    vae = next((n["inputs"].get("vae") for n in wf.values() if str(n.get("class_type")).startswith("VAEDecode")), None)
    if not drawn or not vae:
        raise _m.ToolError(
            _t(
                "Le workflow de ce modèle ne sait pas partir d'une image. L'utilisateur peut en coller un qui contient la marque {image} (Extensions > ComfyUI > Flux…)."
            )
        )
    wf["lutin_image"] = {"class_type": "LoadImage", "inputs": {"image": values["image"]}}
    wf["lutin_size"] = {
        "class_type": "ImageScale",
        "inputs": {
            "image": ["lutin_image", 0],
            "upscale_method": "lanczos",
            "width": values["largeur"],
            "height": values["hauteur"],
            "crop": "center",
        },
    }
    for empty in set(drawn.values()):
        wf[empty] = {"class_type": "VAEEncode", "inputs": {"pixels": ["lutin_size", 0], "vae": vae}}
    for sampler in drawn:
        wf[sampler]["inputs"]["denoise"] = values["force"]
    return wf


@contextmanager
def lent(image):
    """The name under which ComfyUI reads this image: a copy in its `input` folder, removed when the job is over."""
    folder = addons.settings(IDENT).get("dossier") or ""
    entry = Path(folder) / "input" if folder else None
    if entry is None or not Path(folder).is_dir():
        raise _m.ToolError(
            _t("Pour partir d'une image, l'utilisateur doit indiquer le dossier de ComfyUI (Extensions > ComfyUI).")
        )
    copy = entry / f"lutin-{secrets.token_hex(8)}{Path(image).suffix}"
    try:
        entry.mkdir(exist_ok=True)
        shutil.copyfile(image, copy)
    except OSError as error:
        copy.unlink(missing_ok=True)
        raise _m.ToolError(_t("Impossible de donner l'image à ComfyUI : {}").format(error)) from None
    try:
        yield copy.name
    finally:
        from .. import storage

        try:
            storage.delete_file(copy)
        except OSError as error:
            _m.log_event(f"ComfyUI : la copie {copy.name} n'a pas pu être supprimée ({error!r}).")
