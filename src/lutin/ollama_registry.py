"""Download a model from Ollama's library WITHOUT Ollama.

So that another engine (llama.cpp) offers the same models, under the same names, including the community's
("unfiltered") ones.

Ollama's registry speaks the container registry protocol: a small "manifest" lists the pieces of a model, and each
piece is downloaded by its digest (public address, no account). The "model" piece is a GGUF file. Everything is stored
in Ollama's own layout (`manifests/registry.ollama.ai/...` and `blobs/sha256-...`), which allows reading the result
back with ollama_shared_models.py (and, if needed, handing it to Ollama itself). Each piece is verified by its SHA-256
digest; an interrupted download resumes where it stopped. Nothing is installed without a click.
"""

import hashlib
import json
import re
from pathlib import Path

from . import disk_room, ollama_client, ollama_shared_models, updates
from .config import replace_retrying
from .i18n import t as _t

HOST = "registry.ollama.ai"
URL = "https://" + HOST + "/v2/{espace}/{nom}/{genre}/{reference}"
ACCEPT = "application/vnd.docker.distribution.manifest.v2+json"
RE_NAME = re.compile(r"^(?:([A-Za-z0-9][\w.-]*)/)?([A-Za-z0-9][\w.-]*)(?::([A-Za-z0-9][\w.-]*))?$")
RE_DIGEST = re.compile(r"^sha256:([0-9a-f]{64})$")


class RegistryError(Exception):
    """The registry refused, did not answer, or sent something unusable; the message is shown to the user."""


def decompose(model):
    """Split a model name: "qwen3:8b" -> ("library", "qwen3", "8b"); "huihui_ai/x:4b" -> ("huihui_ai", "x", "4b").

    Raises RegistryError if the name is invalid.
    """
    match = RE_NAME.match(str(model or "").strip())
    if not match:
        raise RegistryError(_t("Nom de modèle invalide."))
    return match.group(1) or "library", match.group(2), match.group(3) or "latest"


def read_manifest(model, http=updates.http_get):
    """The manifest of a model, as (parsed manifest, raw bytes). Raises RegistryError if it cannot be obtained."""
    namespace, name, tag = decompose(model)
    try:
        status, _, body = http(
            URL.format(espace=namespace, nom=name, genre="manifests", reference=tag), {"Accept": ACCEPT}, 20
        )
    except OSError as error:
        raise RegistryError(_t("Le registre d'Ollama ne répond pas : {}").format(error)) from error
    if status == 404:
        raise RegistryError("model does not exist: " + str(model))
    if status != 200:
        raise RegistryError(_t("Le registre d'Ollama a répondu {}.").format(status))
    try:
        manifest = json.loads(body.decode("utf-8"))
    except ValueError as error:
        raise RegistryError(_t("Réponse illisible du registre d'Ollama.")) from error
    if not isinstance(manifest, dict) or not isinstance(manifest.get("layers"), list):
        raise RegistryError(_t("Réponse inattendue du registre d'Ollama."))
    return manifest, body


def _file_digest(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _chunks(manifest):
    """[(hexadecimal digest, size, type)] of all the pieces, in order: configuration, then layers."""
    result = []
    config = [manifest.get("config")] if isinstance(manifest.get("config"), dict) else []
    for piece in config + [layer for layer in manifest["layers"] if isinstance(layer, dict)]:
        match = RE_DIGEST.match(str(piece.get("digest") or ""))
        if match:
            result.append((match.group(1), int(piece.get("size") or 0), str(piece.get("mediaType") or "")))
    return result


def _missing(destination, size):
    """The bytes of a piece still to come: what an interrupted download left is not taken twice."""
    for path in (destination, destination.with_name(destination.name + ".part")):
        if path.is_file():
            return max(0, size - path.stat().st_size)
    return size


def download(model, dossier, progression=None, http=updates.http_get, recuperer=ollama_client.download_file):
    """Download `modele` into `dossier` (Ollama's layout). progression(text, done, total). Returns the folder.

    Raises RegistryError if the model does not exist, if a piece is corrupted or if the network gives up.
    """
    manifest, raw = read_manifest(model, http)
    files = [
        layer
        for layer in manifest["layers"]
        if isinstance(layer, dict) and layer.get("mediaType") == ollama_shared_models.MODEL_TYPE
    ]
    if not files:
        raise RegistryError(_t("Ce modèle n'a pas de fichier de modèle utilisable par un autre moteur."))
    if len(files) > 1:
        # Stored under their digests, they lose the names by which llama.cpp finds one from the other.
        raise RegistryError(
            _t("Ce modèle est publié en plusieurs fichiers : prends-le sur Hugging Face (Modèles › Rechercher).")
        )
    namespace, name, tag = decompose(model)
    dossier = Path(dossier)
    pieces = _chunks(manifest)
    total = sum(size for _, size, _ in pieces)
    already = 0
    try:
        disk_room.require(
            dossier, sum(_missing(dossier / "blobs" / ("sha256-" + one), size) for one, size, _ in pieces)
        )
    except disk_room.NoRoom as error:
        raise RegistryError(str(error)) from error
    for digest, size, _type in pieces:
        destination = dossier / "blobs" / ("sha256-" + digest)
        if destination.is_file() and destination.stat().st_size == size:
            already += size
            if progression:
                progression(model, already, total)
            continue
        base = already
        try:
            recuperer(
                URL.format(espace=namespace, nom=name, genre="blobs", reference="sha256:" + digest),
                destination,
                (lambda text, done, piece_total, offset=base: progression(model, offset + done, total))
                if progression
                else None,
                taille_min=1,
            )
        except ollama_client.OllamaError as error:
            raise RegistryError(str(error)) from error
        if _file_digest(destination) != digest:
            destination.unlink(missing_ok=True)
            raise RegistryError(
                _t(
                    "Un morceau du modèle est corrompu (empreinte différente) : il a été supprimé, relance le téléchargement."
                )
            )
        already += size
    manifest_path = dossier / "manifests" / HOST / namespace / name / tag
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = manifest_path.with_name(manifest_path.name + ".tmp")
    tmp.write_bytes(raw)
    # The manifest last: a model exists for the others only once it is whole.
    replace_retrying(tmp, manifest_path)
    return dossier


def remove(model, dossier):
    """Delete the manifest of `modele` and the pieces no other model of `dossier` uses.

    Returns the bytes freed (0 if the model was not there).
    """
    from . import storage

    namespace, name, tag = decompose(model)
    dossier = Path(dossier)
    manifest_path = dossier / "manifests" / HOST / namespace / name / tag
    if not manifest_path.is_file():
        return 0
    try:
        to_remove = {digest for digest, _, _ in _chunks(json.loads(manifest_path.read_text(encoding="utf-8")))}
    except (OSError, ValueError):
        to_remove = set()
    storage.delete_file(manifest_path)
    for other in (dossier / "manifests" / HOST).rglob("*"):
        if other.is_file():
            try:
                to_remove -= {digest for digest, _, _ in _chunks(json.loads(other.read_text(encoding="utf-8")))}
            except (OSError, ValueError):
                continue
    freed = 0
    for digest in to_remove:
        path = dossier / "blobs" / ("sha256-" + digest)
        try:
            size = path.stat().st_size
            storage.delete_file(path)
            freed += size
        except OSError:
            pass
    # The folders that became empty.
    for folder in (manifest_path.parent, manifest_path.parent.parent):
        try:
            folder.rmdir()
        except OSError:
            break
    return freed
