"""Files produced during a conversation (PDF, Word, Markdown, video, sound...): a card under the message, with Open,
Download and Delete.

Lutin never opens a file by itself. The "Open" button asks the system (Windows, macOS, Linux) to open it with the
application the user chose for this type of file: the same gesture as a double-click. It only exists from this machine,
and only for document and media types (never a program or a script).

A file is served, opened or deleted only if a Lutin tool recorded it in the conversation AND it lies in a working folder
or in the ComfyUI output folder.
"""

from datetime import datetime
import hashlib
import json
import mimetypes
import re
import threading
import time
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import app_context as _context
from . import config
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

OPENABLE = {
    ".pdf",
    ".docx",
    ".doc",
    ".odt",
    ".rtf",
    ".md",
    ".txt",
    ".csv",
    ".html",
    ".htm",
    ".json",
    ".xlsx",
    ".ods",
    ".pptx",
    ".odp",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".mp4",
    ".webm",
    ".mov",
    ".mkv",
    ".wav",
    ".mp3",
    ".flac",
    ".ogg",
    ".m4a",
    ".zip",
}
# bytes served to the page
MAX_SIZE = 300 * 1024 * 1024


def opening_possible():
    """Can the system be asked to open a file?

    Not in a container nor on a server without a screen: the page then only offers Download.
    """
    if os.environ.get("LUTIN_DOCKER") == "1":
        return False
    if sys.platform.startswith("win") or sys.platform == "darwin":
        return True
    return bool((os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) and shutil.which("xdg-open"))


def identifier(path):
    """Short stable identifier of a file, derived from its path."""
    return hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:12]


def entry(path):
    """Return {id, chemin, nom, taille} for a file to attach to a message."""
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError:
        size = 0
    return {"id": identifier(p), "chemin": str(p), "nom": p.name, "taille": size}


def allowed_roots():
    """Return the folders where files may be served, opened or deleted.

    These are the workspaces, Lutin's own folder and the ComfyUI output folder.
    """
    from . import addons, workspaces

    roots = []
    try:
        roots += [Path(t["chemin"]).resolve() for t in workspaces.entries(_m.read_config())]
    except (OSError, ValueError):
        pass
    roots.append(_context.root().resolve())
    comfyui_folder = addons.settings("comfyui").get("dossier") or ""
    if comfyui_folder:
        roots.append((Path(comfyui_folder) / "output").resolve())
    return roots


def find(ident, file_id):
    """Return (conversation, message, entry) of the file recorded in this conversation. Raise ValueError when it is not
    there.
    """
    c = _m.conv_read(ident)
    for m in c["messages"]:
        for e in m.get("fichiers_joints") or []:
            if e.get("id") == file_id:
                return c, m, e
    raise ValueError(_t("Ce fichier n'est plus dans la conversation."))


def check(item):
    """Return the Path of the file if it exists and lies in an allowed folder. Raise ValueError otherwise."""
    p = Path(item.get("chemin", ""))
    try:
        r = p.resolve()
    except OSError as error:
        raise ValueError(_t("Fichier introuvable.")) from error
    if not r.is_file():
        r = moved(r).resolve()
    if not r.is_file():
        raise ValueError(_t("Ce fichier n'existe plus (déplacé ou supprimé)."))
    if not any(root == r or root in r.parents for root in allowed_roots()):
        raise ValueError(_t("Ce fichier est en dehors des dossiers de travail : refusé."))
    return r


def read(ident, file_id):
    """Return (bytes, MIME type, name) for the download."""
    _, _, e = find(ident, file_id)
    p = check(e)
    if p.stat().st_size > MAX_SIZE:
        raise ValueError(
            _t("Fichier trop gros pour être envoyé à la page ({} Mo au plus) : ouvre-le depuis son dossier.").format(
                MAX_SIZE // (1024 * 1024)
            )
        )
    return p.read_bytes(), mimetypes.guess_type(p.name)[0] or "application/octet-stream", p.name


def open_item(ident, file_id):
    """Ask the system to open the file with its default application."""
    _, _, e = find(ident, file_id)
    p = check(e)
    if p.suffix.lower() not in OPENABLE:
        raise ValueError(
            _t(
                "Ce type de fichier ne s'ouvre pas d'ici (seuls les documents et les médias le permettent) : ouvre-le depuis son dossier."
            )
        )
    launch(p)
    return {"ok": True}


def named_in(ident, address):
    """The file of a working folder that an answer names, whatever the way it was written: a path of the project, a full
    path, a `file://` address (a model often writes one of its own making, `file:///share/…` for a network folder).

    Raise ValueError when it is not there or lies outside the working folders: a link never opens anything else.
    """
    from urllib.parse import unquote

    text = str(address or "").strip()
    if text.lower().startswith("file:"):
        text = unquote(text[5:])
    text = text.replace("\\", "/").split("#")[0].split("?")[0].strip()
    parts = [part for part in text.split("/") if part and part != "."]
    if not parts or ".." in parts or "\0" in text:
        raise ValueError(_t("Fichier introuvable."))
    folder = working_folder(_m.conv_read(ident))
    # From the whole path to its last part: the first that exists in the folder of the conversation is the one meant.
    for start in range(len(parts)):
        tail = parts[start:]
        if ":" in tail[0]:
            continue
        try:
            found = moved(folder / Path(*tail))
            if found.is_file():
                return check({"chemin": str(found)})
        except OSError:
            continue
    raise ValueError(_t("« {} » n'est pas dans le dossier de travail de cette conversation.").format(parts[-1]))


def open_named(ident, address):
    """Open the file an answer names: a document or a page with its application, anything else shown in its folder.
    Return "file" or "folder"."""
    p = named_in(ident, address)
    if p.suffix.lower() in OPENABLE:
        launch(p)
        return "file"
    launch(p.parent)
    return "folder"


def launch(p):
    """Open a file with the system's default application. Raise ValueError if the system refuses."""
    try:
        if sys.platform.startswith("win"):
            # the gesture of a double-click: the application the user chose
            os.startfile(str(p))  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except OSError as error:
        raise ValueError(_t("Le système n'a pas pu ouvrir ce fichier : {}").format(error)) from error


# --------------------------------------------------------------------------- files sent by the user (attachments)
def part_read(piece_id, nom):
    """Return (bytes, MIME type, name) of an attachment, to download it again under its real name."""
    from . import attachments

    p = attachments.path_of(piece_id)
    nom = attachments.clean_name(nom) if nom else p.name
    return p.read_bytes(), mimetypes.guess_type(nom)[0] or "application/octet-stream", nom


def remove(ident, file_id):
    """Remove the card from the conversation and delete the file."""
    from . import storage

    if ident in _m.ACTIVE_TURNS:
        raise ValueError(_t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la."))
    c, m, e = find(ident, file_id)
    deleted = False
    try:
        storage.delete_file(check(e))
        deleted = True
    except (ValueError, OSError):
        # already gone, or outside the allowed folders: the card is removed, the file is not touched
        pass
    m["fichiers_joints"] = [x for x in m["fichiers_joints"] if x.get("id") != file_id]
    if not m["fichiers_joints"]:
        m.pop("fichiers_joints", None)
    _m.conv_write_as_is(c)
    return {"ok": True, "fichier_supprime": deleted}


# ----------------------------------------------- the registry: everything Lutin created, for clean-up
LOCK_REGISTRY = threading.Lock()
MAX_REGISTRY = 5000


def _registry():
    """Return the registry of created files (a dict), or an empty dict when it is missing or malformed."""
    data = _m.read_json(_m.DATA / "fichiers_crees.json", {})
    return data if isinstance(data, dict) else {}


def _write_registry(data):
    """Store the registry in its file, atomically."""
    _m.write_atomic(_m.DATA / "fichiers_crees.json", json.dumps(data, ensure_ascii=False))


def image_entry(image_id, path):
    """Return the registry entry of an image file produced by a tool."""
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError:
        size = 0
    return {"id": image_id, "genre": "image", "chemin": str(p), "nom": p.name, "taille": size}


def save(entrees, conversation):
    """Record created files in the registry, once each, with the conversation they come from and the date."""
    if not entrees:
        return
    with LOCK_REGISTRY:
        reg = _registry()
        listed = reg.get("liste") if isinstance(reg.get("liste"), list) else []
        known = {e.get("id") for e in listed}
        for e in entrees:
            if e.get("id") and e["id"] not in known:
                # written again after its folder was renamed: the same file, once
                listed = [other for other in listed if other.get("chemin") != e.get("chemin")]
                listed.append(dict(e, conversation=conversation, date=int(time.time())))
        reg["liste"] = listed[-MAX_REGISTRY:]
        _write_registry(reg)


def _from_the_conversations():
    """Files already recorded in conversations that predate the registry: taken over once only."""
    from . import answer_versions, store

    found = []
    for c in store.every():
        try:
            when = int(datetime.fromisoformat(str(c.get("maj") or c.get("date"))).timestamp())
        except ValueError:
            when = 0
        for m in answer_versions.every_message(c):
            found.extend(
                dict(e, genre="fichier", conversation=c["id"], date=when) for e in m.get("fichiers_joints") or []
            )
            for i in m.get("medias") or []:
                file_path = (m.get("medias_fichiers") or {}).get(i)
                if file_path:
                    found.append(dict(image_entry(i, file_path), conversation=c["id"], date=when))
    return found


def entries():
    """Return the created files that still exist, newest first, with their size.

    Files gone from the disk leave the registry.
    """
    with LOCK_REGISTRY:
        reg = _registry()
        listed = reg.get("liste") if isinstance(reg.get("liste"), list) else []
        if not reg.get("rempli"):
            known = {e.get("id") for e in listed}
            listed += [e for e in _from_the_conversations() if e["id"] not in known]
            reg["rempli"] = True
        kept, out = [], []
        for e in listed:
            p = Path(e.get("chemin", ""))
            try:
                if not p.is_file():
                    continue
                size = p.stat().st_size
            except OSError:
                continue
            kept.append(e)
            out.append(
                {
                    "id": e["id"],
                    "genre": e.get("genre", "fichier"),
                    "nom": e.get("nom") or p.name,
                    "chemin": str(p),
                    "taille": size,
                    "date": e.get("date", 0),
                    "conversation": e.get("conversation", ""),
                    "conversation_existe": _m.conv_exists(e.get("conversation", ""))
                    if e.get("conversation")
                    else False,
                }
            )
        if len(kept) != len(listed) or not _registry().get("rempli"):
            reg["liste"] = kept
            _write_registry(reg)
    out.sort(key=lambda x: -x["date"])
    return {"liste": out, "total": sum(x["taille"] for x in out)}


def _remove_directly(e):
    """Delete a created file from the disk, and its image bytes when no conversation still cites them."""
    from . import storage

    storage.delete_file(check(e))
    if e.get("genre") == "image":
        from . import images

        if e["id"] not in images.referenced():
            try:
                storage.delete_file(images.path_of(e["id"]))
            except (OSError, ValueError):
                pass


def remove_selection(ids):
    """Delete these created files, from the disk and from the conversations that show them, and drop them from the
    registry.

    Return what was done and what could not be.
    """
    from . import change_review

    wanted = set(ids)
    reg = _registry()
    targets = [e for e in (reg.get("liste") or []) if e.get("id") in wanted]
    done, ignored, freed = [], [], 0
    for e in targets:
        size = 0
        try:
            size = Path(e["chemin"]).stat().st_size
        except OSError:
            pass
        conv = e.get("conversation", "")
        try:
            if conv in _m.ACTIVE_TURNS:
                raise ValueError(_t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la."))
            try:
                if conv and _m.conv_exists(conv):
                    (change_review.delete_media(conv, e["id"]) if e.get("genre") == "image" else remove(conv, e["id"]))
                    if Path(e["chemin"]).is_file():
                        # the conversation no longer showed this file: it is deleted all the same
                        _remove_directly(e)
                else:
                    _remove_directly(e)
            except ValueError as error:
                if conv in _m.ACTIVE_TURNS:
                    # an answer started in the meantime: we touch nothing
                    raise ValueError(
                        _t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la.")
                    ) from error
                if Path(e["chemin"]).is_file():
                    # the conversation no longer has the card: the file itself is deleted
                    _remove_directly(e)
            done.append(e["id"])
            freed += size
        except (ValueError, OSError) as error:
            ignored.append({"nom": e.get("nom", ""), "raison": str(error)})
    with LOCK_REGISTRY:
        reg = _registry()
        reg["liste"] = [e for e in (reg.get("liste") or []) if e.get("id") not in set(done)]
        _write_registry(reg)
    return {"supprimes": len(done), "libere": freed, "ignores": ignored}


def _name_folder_conversation(title, ident):
    """Return "<short title>-<end of the identifier>": readable, and found again by its end whatever the title.

    The title changes: the folder follows it (`follow_title`).
    """
    import unicodedata

    raw = unicodedata.normalize("NFKD", str(title or "")).encode("ascii", "ignore").decode("ascii").lower()
    slug = "-".join(re.findall(r"[a-z0-9]+", raw))[:40].strip("-") or "conversation"
    return "{}-{}".format(slug, re.sub(r"\W", "", str(ident))[-6:] or "conv")


def folder_of_conversation(ident, titre="", creer=False, root=None):
    """Return the folder where this conversation's output goes (documents, exports, images, audio...).

    It sits in the working folder (`root`: the one of the turn unless said), next to the other conversations but never
    mixed with them. An existing folder is found by the end of the identifier. It is created only when `creer` is true.
    """
    base = Path(root or _context.root()) / "conversations"
    end = "-" + _name_folder_conversation("", ident).rsplit("-", 1)[-1]
    try:
        for folder in base.iterdir() if base.is_dir() else ():
            if folder.is_dir() and folder.name.endswith(end):
                return folder
    except OSError:
        pass
    folder = base / _name_folder_conversation(titre, ident)
    if creer:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


# As `_name_folder_conversation` ends a name (storage.conv_new): a project may have a folder « conversations » of its own, with
# « chat-list » beside « side-list ».
_NAMED = re.compile(r".+(-[0-9a-f]{6})")


def moved(path):
    """`path`, or where it is now when the folder of its conversation took another name since: an old link, a path the model
    read before, what a request kept to be undone, all still lead to the file."""
    path = Path(path)
    parts = path.parts
    for at in range(len(parts) - 1, 0, -1):
        end = _NAMED.fullmatch(parts[at])
        if parts[at - 1] != "conversations" or not end:
            continue
        base = Path(*parts[:at])
        try:
            if (base / parts[at]).exists() or not base.is_dir():
                return path
            now = next((one for one in base.iterdir() if one.name.endswith(end.group(1)) and one.is_dir()), None)
        except OSError:
            return path
        return now.joinpath(*parts[at + 1 :]) if now else path
    return path


def working_folder(conv):
    """The folder of the project this conversation works in, whichever project is in use."""
    from . import workspaces

    config = _m.read_config()
    workspace = workspaces.by_id(config, conv["travail"]) if conv.get("travail") else None
    workspace = workspace or workspaces.active(config)
    return Path(workspace["chemin"]) if workspace else _context.root()


def place_of(conv):
    """The project this conversation works in and its own folder there: `{project, path, exists}`, None without a project."""
    from . import workspaces

    config = _m.read_config()
    workspace = workspaces.by_id(config, conv["travail"]) if conv.get("travail") else None
    workspace = workspace or workspaces.active(config)
    if workspace is None:
        return None
    folder = folder_of_conversation(conv["id"], conv.get("titre", ""), root=workspace["chemin"])
    return {
        "project": workspace["id"],
        "path": folder.relative_to(Path(workspace["chemin"])).as_posix(),
        "exists": folder.is_dir(),
    }


def follow_title(conv):
    """The folder of `conv` takes the name of its title, and what the conversation says of it follows: its messages, its links,
    the requests that can be undone, the list of the files made. `conv` is changed, not saved.

    True when the folder was renamed. A folder in use (a program runs in it, Windows holds a file) keeps its name: nothing is
    lost, it is found by its end."""
    folder = folder_of_conversation(conv["id"], conv.get("titre", ""), root=working_folder(conv))
    name = _name_folder_conversation(conv.get("titre", ""), conv["id"])
    target = folder.with_name(name)
    if folder.name == name or not folder.is_dir() or folder.is_symlink() or target.exists():
        return False
    try:
        config.replace_retrying(folder, target)  # an antivirus or an indexer holds a new file for a moment
    except OSError as error:
        _m.log_event(f"Le dossier de la conversation garde son nom : {error}")
        return False
    old = folder.name
    for key, value in list(conv.items()):
        if key not in ("id", "titre", "travail"):
            conv[key] = _renamed(value, old, name)
    _rename_backups(conv, old, name)
    from . import shown_files

    shown_files.follow(folder, target)
    with LOCK_REGISTRY:
        reg = _registry()
        if isinstance(reg.get("liste"), list):
            for e in reg["liste"]:
                if isinstance(e, dict) and folder in Path(str(e.get("chemin", ""))).parents:
                    e["chemin"] = str(target / Path(e["chemin"]).relative_to(folder))
            _write_registry(reg)
    return True


def made_by(path):
    """The conversation that made this file, or « »."""
    with LOCK_REGISTRY:
        listed = _registry().get("liste")
    return next((e.get("conversation", "") for e in listed or () if Path(str(e.get("chemin", ""))) == Path(path)), "")


def follow_file(before, after):
    """The file `before` is now `after`: the list of the files made and the card in its conversation lead to it."""
    before, after = Path(before), Path(after)
    conversation = made_by(before)
    with LOCK_REGISTRY:
        reg = _registry()
        found = [e for e in reg.get("liste") or () if Path(str(e.get("chemin", ""))) == before]
        for e in found:
            e.update(chemin=str(after), nom=after.name)
        if found:
            _write_registry(reg)
    if not conversation or not _m.conv_exists(conversation):
        return
    conv = _m.conv_read(conversation)
    cards = [
        e for m in conv["messages"] for e in m.get("fichiers_joints") or () if Path(str(e.get("chemin", ""))) == before
    ]
    for e in cards:
        e.update(chemin=str(after), nom=after.name)
    if cards:
        _m.conv_write_as_is(conv)


def _renamed(value, old, new):
    """`value` with the name of the folder replaced in every text it holds. The name ends like the identifier of the
    conversation: it is never an ordinary word."""
    if isinstance(value, str):
        return value.replace(old, new) if old in value else value
    if isinstance(value, list):
        return [_renamed(one, old, new) for one in value]
    if isinstance(value, dict):
        return {key: _renamed(one, old, new) for key, one in value.items()}
    return value


def _rename_backups(conv, old, new):
    """What each request kept of its files is under their path: moved with them, so that « undo » shows and finds the new name."""
    from . import change_review

    before, after = f"conversations/{old}/", f"conversations/{new}/"
    for turn in change_review.undoable_turns(conv):
        kept = _m.DATA / "sauvegardes" / turn["id"]
        manifest = _m.read_json(kept / "_tour.json", None)
        if not isinstance(manifest, dict) or not any(
            str(path).startswith(before) for path in manifest.get("fichiers") or ()
        ):
            continue
        try:
            if (kept / before).is_dir():
                (kept / before).rename(kept / after)
        except OSError:
            continue  # its old paths still lead to the files (`moved`)
        manifest["fichiers"] = {
            after + path[len(before) :] if path.startswith(before) else path: state
            for path, state in manifest["fichiers"].items()
        }
        _m.write_atomic(kept / "_tour.json", json.dumps(manifest, ensure_ascii=False, indent=1))


def path_for(conv, name):
    """Where a file made for this conversation goes, from the folder of the project; its name alone without a conversation."""
    ident = (conv or {}).get("id", "")
    if ident:
        try:
            folder = folder_of_conversation(ident, conv.get("titre", ""))
            return (folder / name).relative_to(_context.root()).as_posix()
        except ValueError:
            pass
    return name


def instruction_folder(conv):
    """Tell the model where to put what it produces FOR this conversation.

    Empty without a conversation (command line, tests).
    """
    ident = (conv or {}).get("id", "")
    if not ident:
        return ""
    folder = folder_of_conversation(ident, (conv or {}).get("titre", ""))
    try:
        rel = folder.relative_to(_context.root()).as_posix()
    except ValueError:
        return ""
    return _t(
        "\n\n# DOSSIER DE CETTE CONVERSATION\nRange dans « {} » ce que tu produis POUR cette conversation (documents, exports, images, audio, résultats de recherche, brouillons) : il se crée tout seul à la première écriture et évite de mélanger les conversations. "
        "Le code et les fichiers du projet restent là où le projet les attend."
    ).format(rel)


def folders_conversation(ident):
    """Return the folders of one conversation: its own folder, then those where it created files (five at most).

    The result is a list of {chemin, role}, only with folders that exist and are allowed. It feeds the conversation's
    "⋯" menu, to open where it works without searching.
    """
    from . import workspaces

    cfg = _m.read_config()
    conv = _m.conv_read(ident)
    workspace = workspaces.by_id(cfg, conv["travail"]) if conv.get("travail") else None
    workspace = workspace or workspaces.active(cfg)
    allowed = allowed_roots()
    seen, out = set(), []

    def add(p, role):
        try:
            r = Path(p).resolve()
        except OSError:
            return
        if r in seen or not r.is_dir() or not any(root == r or root in r.parents for root in allowed):
            return
        seen.add(r)
        out.append({"chemin": str(r), "role": role})

    try:
        folder = folder_of_conversation(ident, conv.get("titre", ""), root=working_folder(conv))
        if folder.is_dir():
            # this conversation's own folder, when it exists (it is created at the first write)
            add(folder, "conversation")
    except OSError:
        pass
    if workspace:
        add(workspace["chemin"], "travail")
    for e in reversed([x for x in (_registry().get("liste") or []) if x.get("conversation") == ident]):
        if len(out) >= 6:
            break
        add(Path(e.get("chemin", "")).parent, "fichiers")
    return out


def open_folder_conversation(ident, path):
    """Open one of the conversation's folders in the file explorer.

    Never a path other than those returned by folders_conversation.
    """
    if not opening_possible():
        raise ValueError(
            _t(
                "L'ouverture d'un dossier ne marche que depuis cette machine (pas sous Docker ni sur un serveur sans écran) : copie le chemin, ou télécharge les fichiers depuis la conversation."
            )
        )
    allowed = {d["chemin"] for d in folders_conversation(ident)}
    if str(path) not in allowed:
        raise ValueError(_t("Ce dossier n'est pas un dossier de cette conversation."))
    launch(Path(path))
    return {"ok": True}


def open_folder(file_id):
    """Open the folder that holds a created file (in the file explorer)."""
    e = next((x for x in (_registry().get("liste") or []) if x.get("id") == file_id), None)
    if e is None:
        raise ValueError(_t("Ce fichier n'est plus dans la liste."))
    p = check(e)
    launch(p.parent)
    return {"ok": True}
