"""The models of llama.cpp.

The models read from Ollama or downloaded from its library, and the GGUF files searched, downloaded and deleted on
Hugging Face.
"""

import re
import time
import urllib.error
import urllib.parse

from .. import disk_room, engines, gguf_parts, offline
from ..i18n import t as _t
from .common import API_HF, RE_FILE, RE_REPO, SERVER, SHARED_CACHE, EngineError, _http_json


def local_name(file):
    """The name here of the file at the path `file` of a repository. Its folder is kept in the name, unless the file says
    it already (« UD-Q4_K_M/model-UD-Q4_K_M-00001-of-00002.gguf »)."""
    folder, _slash, name = file.rpartition("/")
    return name if folder and folder.rpartition("/")[2].lower() in name.lower() else file.replace("/", "_")


def installed_name(file):
    """The name here of the model whose (first) file is at the path `file` of a repository."""
    return gguf_parts.whole_name(local_name(file))[: -len(".gguf")]


class LlamaCppModelFilesMixin:
    """The models of `LlamaCppEngine`: GGUF files from Hugging Face and the models shared with Ollama."""

    def shared(self):
        """Return the models usable by their Ollama name (`qwen3:8b`).

        Those are the models Ollama already downloaded (read in place, `origine` "ollama") and those Lutin downloaded
        for llama.cpp from the same library (`origine` "lutin"): {name: {fichier, taille, projecteur, origine}}.
        OLLAMA's models are not read under Docker (another container), nor with an external server, nor when the user
        turned sharing off (setting `partager_ollama`); the ones LUTIN downloads for llama.cpp are always listed, Docker
        included (otherwise a downloaded model never showed up). Read again at most every 10 seconds (the page asks
        often).
        """
        if self.is_external():
            return {}
        in_docker = engines.CONTEXT["en_docker"]()
        folder = (
            None
            if in_docker
            else (engines.CONTEXT["dossier_ollama"]() if self.config().get("partager_ollama") is not False else None)
        )
        key = (str(folder or ""), str(self.library()))
        cache = SHARED_CACHE
        if cache.get("cle") == key and time.time() - cache.get("quand", 0) < 10:
            return cache["modeles"]
        from .. import ollama_shared_models

        read_models = (
            {name: dict(entry, origine="ollama") for name, entry in ollama_shared_models.read_shared(folder).items()}
            if folder
            else {}
        )
        read_models.update(
            {
                name: dict(entry, origine="lutin")
                for name, entry in ollama_shared_models.read_shared(self.library()).items()
            }
        )
        cache.update(cle=key, quand=time.time(), modeles=read_models)
        return read_models

    def download_from_ollama(self, model, progress):
        """Download a model from the Ollama library (any: official or community) for llama.cpp, without Ollama."""
        if self.is_external():
            raise EngineError(_t("Un serveur externe gère ses modèles lui-même."))
        if engines.CONTEXT["hors_ligne"]():
            raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
        from .. import ollama_registry

        ollama_registry.download(model, self.library(), progress)
        SHARED_CACHE.clear()

    # -- the models (GGUF files)
    def downloadable(self):
        """Tell whether models can be downloaded here, and why not when they cannot."""
        if self.is_external():
            return {"possible": False, "raison": _t("Un serveur externe gère ses modèles lui-même."), "genre": "aucun"}
        if engines.CONTEXT["hors_ligne"]():
            return {"possible": False, "raison": _t("Mode hors ligne : aucun téléchargement."), "genre": "huggingface"}
        return {
            "possible": True,
            "raison": _t("Les modèles se trouvent sur Hugging Face, au format GGUF."),
            "genre": "huggingface",
        }

    def search_models(self, term, http_json=None):
        """Return the Hugging Face GGUF repositories that match (the most downloaded first)."""
        term = re.sub(r"[^\w.\- ]", "", str(term or ""))[:60].strip()
        if not term:
            raise EngineError(_t("Écris le nom d'un modèle à chercher (par exemple qwen3 ou gemma)."))
        url = (
            API_HF
            + "?"
            + urllib.parse.urlencode(
                {"search": term, "filter": "gguf", "sort": "downloads", "direction": "-1", "limit": "15"}
            )
        )
        try:
            results = (http_json or _http_json)(url)
        except offline.OfflineError:
            raise
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise EngineError(_t("Hugging Face ne répond pas : {}").format(error)) from error
        return [
            {
                "id": repo.get("id", ""),
                "telechargements": int(repo.get("downloads") or 0),
                "likes": int(repo.get("likes") or 0),
            }
            for repo in results
            if RE_REPO.match(str(repo.get("id", "")))
        ]

    def repo_files(self, repo, http_json=None):
        """Return the models of a repository, in all its folders: {fichier, taille} of each.

        A model published in several files is one entry: its first file, with the size of them all. The parts of a
        model (image projector, importance matrix, multi-token prediction head: gguf_parts) are left out.
        """
        sizes = gguf_parts.grouped(self._repo_sizes(repo, http_json))
        return sorted(
            ({"fichier": path, "taille": size} for path, size in sizes.items()), key=lambda item: item["taille"]
        )

    def _repo_sizes(self, repo, http_json=None):
        """{path: size} of the .gguf files of a repository, in all its folders."""
        if not RE_REPO.match(str(repo or "")):
            raise EngineError(_t("Nom de dépôt invalide (attendu : auteur/nom)."))
        try:
            listing = (http_json or _http_json)(f"{API_HF}/{repo}/tree/main?recursive=true")
        except offline.OfflineError:
            raise
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise EngineError(_t("Hugging Face ne répond pas : {}").format(error)) from error
        return {
            str(entry["path"]): int((entry.get("lfs") or {}).get("size") or entry.get("size") or 0)
            for entry in listing
            if entry.get("type") == "file" and RE_FILE.match(str(entry.get("path", "")))
        }

    def download_model(self, repo, filename, progress, download=None, http_json=None):
        """Download a GGUF model from Hugging Face into the models folder and return the model name.

        Its image projector comes with it when the repository has one: without it the model sees nothing. A model in
        several files is downloaded whole, its first file last: a set is listed from its first file on, so a download
        that was cut never looks like a model that is here, and starting it again takes what is missing."""
        if not self.downloadable()["possible"]:
            raise EngineError(self.downloadable()["raison"])
        if not RE_REPO.match(str(repo or "")) or not RE_FILE.match(str(filename or "")) or ".." in str(filename):
            raise EngineError(_t("Dépôt ou fichier invalide."))
        from .. import ollama_client

        files = gguf_parts.files_of(filename)
        sizes = self._repo_sizes(repo, http_json)
        if any(file not in sizes for file in files):
            raise EngineError(_t("Il manque des fichiers de ce modèle dans son dépôt : je ne peux pas le télécharger."))
        targets = {file: local_name(file) for file in files}
        eyes = gguf_parts.projector_in(sizes)
        if eyes:
            targets[eyes] = gguf_parts.projector_name(local_name(filename))
        whole, before = sum(sizes[file] for file in targets), 0
        try:
            disk_room.require(
                self.models_folder(), whole - sum(self._held(targets[file], sizes[file]) for file in targets)
            )
        except disk_room.NoRoom as error:
            raise EngineError(str(error)) from error
        for file in reversed(targets):
            destination = self.models_folder() / targets[file]
            if destination.is_file() and destination.stat().st_size == sizes[file]:
                before += sizes[file]
                continue
            url = f"https://huggingface.co/{repo}/resolve/main/{urllib.parse.quote(file)}"

            def follow(text="", done=0, total=0, before=before):
                progress(text, before + done, whole or total)

            try:
                (download or ollama_client.download_file)(url, destination, follow, taille_min=1_000_000)
            except (RuntimeError, OSError) as error:
                raise EngineError(str(error)) from error
            if destination.is_file() and sizes[file] and destination.stat().st_size != sizes[file]:
                destination.unlink(missing_ok=True)
                raise EngineError(
                    _t("Le fichier reçu n'a pas la taille annoncée : il a été supprimé, relance le téléchargement.")
                )
            before += sizes[file]
        return installed_name(filename)

    def _held(self, name, size):
        """The bytes of a file already here, whole or begun: they are not downloaded again."""
        path = self.models_folder() / name
        found = [one.stat().st_size for one in (path, path.with_name(path.name + ".part")) if one.is_file()]
        return min(size, max(found, default=0))

    def delete_model(self, name):
        """Delete a model: a file of the models folder, or one downloaded from the Ollama library (never Ollama's own). One
        used where another tool put it only leaves the list."""
        shared = self.shared().get(str(name))
        if shared is not None and not gguf_parts.first_file(self.models_folder(), name).is_file():
            if shared.get("origine") == "ollama":
                raise EngineError(
                    _t(
                        "« {} » appartient à Ollama : supprime-le depuis Ollama (llama.cpp ne fait que le lire)."
                    ).format(name)
                )
            from .. import ollama_registry

            with SERVER["verrou"]:
                if SERVER["modele"] == name:
                    self.stop()
            ollama_registry.remove(str(name), self.library())
            self.forget_extras(name)
            SHARED_CACHE.clear()
            return
        if self._added_file(name) is not None:
            self.forget_added(name)  # used where it is: only Lutin's list changes
            self.forget_extras(name)
            return
        model_file = self._model_file(name)
        with SERVER["verrou"]:
            if SERVER["modele"] == name:
                self.stop()
        self.forget_extras(name)
        for file in (*gguf_parts.files_of(model_file.name), gguf_parts.projector_name(model_file.name)):
            model_file.with_name(file).unlink(missing_ok=True)
