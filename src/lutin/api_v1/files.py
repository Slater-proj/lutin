"""Files around a conversation: the uploads (images, attachments), what a tool produced, the created files and the
locations used, the documents, the notes and the search by meaning."""

from __future__ import annotations

import urllib.parse

from .. import attachments
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import images
from .. import offline
from .. import produced_files
from .. import speech
from ..i18n import t as _t
from .routing import ApiError, Binary, CONFIGURATOR, PREFIX, READ, SESSION, route
from .remote import RE_FILE_ID
from .chat import _not_running, _read
from .dictation import answering_settings, hearing_errors


# -------------------------------------------------------------------------------------------------------------- uploads
@route("POST", "/images", SESSION, raw=True, limit=images.MAX_SIZE)
def upload_image(request):
    """An image for the next message: the bytes of a PNG, JPEG, GIF or WebP as the body (the type is recognised from the
    content, never from a header). Answers its identifier."""
    identifier = images.save(request.raw)
    return 201, {"id": identifier, "url": f"{PREFIX}/images/{identifier}"}


@route("GET", "/images/{id}", READ)
def image(request):
    """An image sent in a conversation. READ: a browser tag cannot send the page token, the session cookie is what it
    has."""
    try:
        data, content_type = images.read_image(request.params["id"])
    except ValueError:
        raise ApiError(404, "not_found", _t("Image inconnue.")) from None
    return Binary(data, content_type, {"Content-Security-Policy": "default-src 'none'; sandbox"})


@route("POST", "/attachments", SESSION, raw=True, limit=attachments.MAX_SIZE)
def upload_attachment(request):
    """A document for the next message: the bytes of the file as the body, its name in `X-Name` (URL-encoded). The text
    is extracted at once: a file with none is refused. A recording (WAV, MP3, FLAC, recognised from its first bytes) also answers
    `recording`: "heard" when the model of the conversation takes it as it is, "transcribed" when its words were written
    down here. Which model answers: `?conversation=`, and `?engine=&model=` when another one was chosen for the message.
    409 `nothing_hears` or `needs_wav` when it cannot be used (see POST /speech/transcriptions)."""
    name = urllib.parse.unquote(request.handler.headers.get("X-Name") or "")
    if speech.kind_of(request.raw):
        with hearing_errors():
            identifier, shown, words = attachments.save_recording(request.raw, name, answering_settings(request))
        recording = "heard" if words is None else "transcribed"
        return 201, {"id": identifier, "name": shown, "characters": len(words or ""), "recording": recording}
    identifier, shown, characters = attachments.save(request.raw, name)
    return 201, {"id": identifier, "name": shown, "characters": characters}


@route("GET", "/attachments/{id}", READ)
def download_attachment(request):
    """A document sent in a conversation, as it was sent. READ, like the images: a link in the page carries the session
    cookie and not the page token. Always a download, never displayed (a document is not trusted to be harmless in the
    page's own origin); `?name=` is the name the file is saved under."""
    try:
        data = attachments.path_of(request.params["id"]).read_bytes()
    except (ValueError, OSError):
        raise ApiError(404, "not_found", _t("Fichier joint inconnu.")) from None
    name = attachments.clean_name(request.query.get("name") or "") or request.params["id"]
    quoted = urllib.parse.quote(name)
    return Binary(
        data,
        "application/octet-stream",
        {
            "Content-Disposition": "attachment; filename*=UTF-8''" + quoted,
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ------------------------------------------------------------------------------------------------- what a tool produced
# A tool result can carry the images a tool generated (`medias`: identifiers read through GET /images/{id},
# `medias_fichiers`: where each is saved) and the files it created (`fichiers_joints`: {id, nom, taille, chemin}). The
# stored messages keep these names, as they keep `pieces`. Opening and deleting act on this machine's disk:
# `configurator`, as on the old page; downloading is a link, so READ.
def _produced_file(identifier, file_id):
    if not RE_FILE_ID.match(file_id):
        raise ApiError(404, "not_found", _t("Ce fichier n'est plus dans la conversation."))
    _read(identifier)
    try:
        produced_files.find(identifier, file_id)
    except ValueError as missing:
        raise ApiError(404, "not_found", str(missing)) from None


@route("GET", "/conversations/{id}/files/{file}", READ)
def download_produced_file(request):
    """A file a tool created in this conversation, read from its place on the disk (only inside the allowed folders).
    Always a download, as the attachments."""
    identifier, file_id = request.params["id"], request.params["file"]
    _produced_file(identifier, file_id)
    try:
        data, _, name = produced_files.read(identifier, file_id)
    except ValueError as missing:
        raise ApiError(404, "not_found", str(missing)) from None
    return Binary(
        data,
        "application/octet-stream",
        {
            "Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(name),
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


@route("POST", "/conversations/{id}/files/{file}/open", CONFIGURATOR)
def open_produced_file(request):
    """Asks this machine's system to open the file with the application chosen for its type (documents and media only).
    409 `cannot_open` otherwise."""
    identifier, file_id = request.params["id"], request.params["file"]
    _produced_file(identifier, file_id)
    if not produced_files.opening_possible():
        raise ApiError(
            409, "cannot_open", _t("Ce système ne peut pas ouvrir de fichier (pas d'écran) : télécharge-le plutôt.")
        )
    try:
        produced_files.open_item(identifier, file_id)
    except ValueError as refused:
        raise ApiError(409, "cannot_open", str(refused)) from None
    return {"opened": True}


@route("POST", "/conversations/{id}/open-named", CONFIGURATOR)
def open_named_file(request):
    """`{"path"}`: a file an answer names (a path of the project, a full path or a `file://` address), looked for in the
    folder of the conversation only, then opened by this machine's system; a type that does not open is shown in its
    folder. `{opened: "file"|"folder"}`. 409 `cannot_open` otherwise."""
    identifier, path = request.params["id"], request.body.get("path")
    if set(request.body) != {"path"} or not isinstance(path, str) or not path.strip() or len(path) > 2000:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("path"))
    _read(identifier)
    if not produced_files.opening_possible():
        raise ApiError(
            409, "cannot_open", _t("Ce système ne peut pas ouvrir de fichier (pas d'écran) : télécharge-le plutôt.")
        )
    try:
        return {"opened": produced_files.open_named(identifier, path)}
    except ValueError as refused:
        raise ApiError(409, "cannot_open", str(refused)) from None


@route("DELETE", "/conversations/{id}/files/{file}", CONFIGURATOR)
def delete_produced_file(request):
    """Removes the file from the conversation and deletes it from the disk (when it is still inside the allowed
    folders). 409 `turn_running` during an answer."""
    identifier, file_id = request.params["id"], request.params["file"]
    _produced_file(identifier, file_id)
    _not_running(identifier)
    try:
        done = produced_files.remove(identifier, file_id)
    except ValueError as refused:
        raise ApiError(409, "turn_running", str(refused)) from None
    return {"deleted": True, "file_deleted": bool(done["fichier_supprime"])}


@route("DELETE", "/conversations/{id}/media/{image}", CONFIGURATOR)
def delete_generated_image(request):
    """Removes a generated image from the conversation, deletes the copy Lutin keeps when nothing cites it any more, and
    the file in ComfyUI's output folder."""
    identifier, image_id = request.params["id"], request.params["image"]
    if not RE_FILE_ID.match(image_id) or not any(
        image_id in (message.get("medias") or []) for message in _read(identifier)["messages"]
    ):
        raise ApiError(404, "not_found", _t("Cette image n'est plus dans la conversation."))
    _not_running(identifier)
    try:
        done = _m.delete_media(identifier, image_id)
    except ValueError as refused:
        raise ApiError(409, "turn_running", str(refused)) from None
    return {"deleted": True, "file_deleted": bool(done["fichier_supprime"])}


# -------------------------------------------------------------------------------------------- documents, notes, meaning
# What Lutin reads besides the conversations (docs/modernization/PARITY.md, item 14): the documents of the work folder
# (its « documents/ » folders), searched by words; the notes, one line each, that the model may write with its `noter`
# tool and that the person reads or deletes one by one; and the small model of the search by meaning, installed with one
# click.
INSTALL_STATES = {"": "idle", "en cours": "running", "fini": "done", "erreur": "failed"}


def _notes_view():
    from .. import storage

    return {
        "notes": [{"line": n["ligne"], "date": n["date"] or None, "text": n["texte"]} for n in storage.list_notes()]
    }


@route("GET", "/documents", SESSION)
def documents(request):
    """The documents Lutin reads in the work folder: the `folders` it looks in, the `formats` it reads, each file with
    the passages indexed, the files it could not read (`errors`) and the most it keeps (`max`)."""
    from .. import recall

    seen = recall.documents_state()
    return {
        "folders": list(seen["dossiers"]),
        "formats": list(seen["formats"]),
        "files": [{"name": f["nom"], "passages": f["passages"]} for f in seen["fichiers"]],
        "errors": list(seen["erreurs"] or []),
        "max": seen["max"],
    }


@route("GET", "/documents/search", SESSION)
def search_documents(request):
    """`?q=words`: the passages of the documents, notes, skills and conversations that match, best first, each with its
    `source`, `title`, an `extract` and who wrote it (`tier`: person, file, exchange or model). 400 when the words are too vague."""
    from .. import recall

    words = request.query.get("q", "")[:300]
    if not recall.words(words):
        raise ApiError(400, "invalid_request", _t("Requête vide ou trop vague : donne quelques mots-clés."))
    return {
        "passages": [
            {
                "source": p["source"],
                "title": p["titre"],
                "extract": p["extrait"],
                "conversation": bool(p["conversation"]),
                "tier": p["tier"],
            }
            for p in recall.search_documents(words)
        ]
    }


@route("GET", "/notes", SESSION)
def notes(request):
    """The notes, one line each, the oldest first: `{notes: [{line, date, text}]}` (`line` identifies it)."""
    return _notes_view()


@route("POST", "/notes", SESSION)
def add_note(request):
    """`{text}`: a note, dated today. 400 for an empty or too long note."""
    from .. import storage

    if set(request.body) != {"text"} or not isinstance(request.body["text"], str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("text"))
    try:
        storage.add_note(request.body["text"], author="user", source="page")
    except _m.ToolError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None
    return 201, _notes_view()


@route("DELETE", "/notes", SESSION)
def delete_note(request):
    """`?line=` (as GET /notes gave it): deletes that note."""
    from .. import storage

    try:
        storage.delete_note(request.query.get("line", ""))
    except ValueError as missing:
        raise ApiError(404, "not_found", str(missing)) from None
    return _notes_view()


def _meaning_view():
    from .. import embeddings

    seen = embeddings.state()
    install = seen["installation"]
    return {
        "active": bool(seen["actif"]),
        "model": seen["modele"],
        "installed": bool(seen["installe"]),
        "installation": {
            "state": INSTALL_STATES.get(install["etat"], install["etat"]),
            "done_bytes": install["fait"],
            "total_bytes": install["total"],
            "error": install["erreur"],
        },
    }


@route("GET", "/search-by-meaning", SESSION)
def search_by_meaning(request):
    """The search by meaning: on or off (the setting `semantic_search`), its small model, whether it is installed, and
    its download."""
    return _meaning_view()


@route("POST", "/search-by-meaning/install", CONFIGURATOR)
def install_search_model(request):
    """Downloads the small model of the search by meaning (about 270 MB) into Ollama, in the background. 202; 409
    `offline`."""
    from .. import embeddings

    offline.require_online(_t("télécharger un modèle"))
    embeddings.start_installation()
    return 202, _meaning_view()


# --------------------------------------------------------------------------------------------- created files, locations
# What Lutin made and where it keeps things (docs/modernization/PARITY.md, item 17): every file it created (documents,
# images, videos, sounds), to clean up, and every folder it uses with its size and the free space of its disk. Reading
# paths of this machine and deleting are `configurator`, as on the old page.
@route("GET", "/created-files", CONFIGURATOR)
def created_files(request):
    """Every file Lutin created, the newest first: `{files: [{id, kind, name, path, size_bytes, date, conversation,
    conversation_exists}], total_bytes}`. `?conversation=<id>`: only the files of that conversation (its panel « This
    conversation »), `total_bytes` theirs."""
    seen = produced_files.entries()
    wanted = request.query.get("conversation", "")
    kept = [f for f in seen["liste"] if not wanted or f["conversation"] == wanted]
    return {
        "files": [
            {
                "id": f["id"],
                "kind": f["genre"],
                "name": f["nom"],
                "path": f["chemin"],
                "size_bytes": f["taille"],
                "date": f["date"],
                "conversation": f["conversation"] or None,
                "conversation_exists": bool(f["conversation_existe"]),
            }
            for f in kept
        ],
        "total_bytes": seen["total"] if not wanted else sum(int(f["taille"] or 0) for f in kept),
    }


@route("POST", "/created-files/delete", CONFIGURATOR)
def delete_created_files(request):
    """`{ids: [...]}`: deletes those files from the disk and from the conversations that show them. Answers `{deleted,
    freed_bytes, skipped}` (a file of a conversation that is answering is skipped, with why)."""
    ids = request.body.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("ids"))
    done = produced_files.remove_selection(ids[:2000])
    return {"deleted": done["supprimes"], "freed_bytes": done["libere"], "skipped": [str(s) for s in done["ignores"]]}


@route("POST", "/created-files/{id}/open-folder", CONFIGURATOR)
def open_created_file_folder(request):
    """Opens the folder of that file in the file explorer of this machine. 409 `cannot_open` without a screen."""
    if not produced_files.opening_possible():
        raise ApiError(
            409,
            "cannot_open",
            _t(
                "L'ouverture d'un dossier ne marche que depuis cette machine (pas sous Docker ni sur un serveur sans écran) : copie le chemin, ou télécharge les fichiers depuis la conversation."
            ),
        )
    produced_files.open_folder(request.params["id"])
    return {"opened": True}


@route("GET", "/locations", CONFIGURATOR)
def locations_used(request):
    """Every folder Lutin uses (configuration, data, memory, cache, Ollama's models, the work folders): `{locations:
    [{key, name, path, explanation, exists, size_bytes, disk: {free, total, root}}], data_detail: [{name, size_bytes}]}`
    (the biggest subfolders of the data)."""
    from .. import locations

    seen = locations.list_locations()
    return {
        "locations": [
            {
                "key": line["cle"],
                "name": line["nom"],
                "path": line["chemin"],
                "explanation": line["explication"],
                "exists": bool(line["existe"]),
                "size_bytes": line["taille"],
                "disk": line["disque"]
                and {
                    "free": line["disque"]["libre"],
                    "total": line["disque"]["total"],
                    "root": line["disque"]["racine"],
                },
            }
            for line in seen["lignes"]
        ],
        "data_detail": [{"name": d["nom"], "size_bytes": d["taille"]} for d in seen["donnees_detail"]],
    }
