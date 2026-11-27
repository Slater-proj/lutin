"""The models of llama.cpp.

The models read from Ollama or downloaded from its library, and the GGUF files searched, downloaded and deleted on
Hugging Face.
"""

import re
import time
import urllib.error
import urllib.parse

from .. import engines, offline
from ..i18n import t as _t
from .common import API_HF, RE_FILE, RE_REPO, RE_SHARD, SERVER, SHARED_CACHE, EngineError, _http_json


class LlamaCppModelFilesMixin:
    """The models of `LlamaCppEngine`: GGUF files from Hugging Face and the models shared with Ollama."""

    def partages(self):
        """Return the models usable by their Ollama name (`qwen3:8b`).

        Those are the models Ollama already downloaded (read in place, `origine` "ollama") and those Lutin downloaded
        for llama.cpp from the same library (`origine` "lutin"): {name: {fichier, taille, projecteur, origine}}.
        OLLAMA's models are not read under Docker (another container), nor with an external server, nor when the user
        turned sharing off (setting `partager_ollama`); the ones LUTIN downloads for llama.cpp are always listed, Docker
        included (otherwise a downloaded model never showed up). Read again at most every 10 seconds (the page asks
        often).
        """
        if self.externe():
            return {}
        in_docker = engines.CONTEXT["en_docker"]()
        folder = (
            None
            if in_docker
            else (engines.CONTEXT["dossier_ollama"]() if self.config().get("partager_ollama") is not False else None)
        )
        key = (str(folder or ""), str(self.bibliotheque()))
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
                for name, entry in ollama_shared_models.read_shared(self.bibliotheque()).items()
            }
        )
        cache.update(cle=key, quand=time.time(), modeles=read_models)
        return read_models

    def telecharger_ollama(self, modele, progression):
        """Download a model from the Ollama library (any: official or community) for llama.cpp, without Ollama."""
        if self.externe():
            raise EngineError(_t("Un serveur externe gère ses modèles lui-même."))
        if engines.CONTEXT["hors_ligne"]():
            raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
        from .. import ollama_registry

        ollama_registry.download(modele, self.bibliotheque(), progression)
        SHARED_CACHE.clear()

    # -- the models (GGUF files)
    def telechargeable(self):
        """Tell whether models can be downloaded here, and why not when they cannot."""
        if self.externe():
            return {"possible": False, "raison": _t("Un serveur externe gère ses modèles lui-même."), "genre": "aucun"}
        if engines.CONTEXT["hors_ligne"]():
            return {"possible": False, "raison": _t("Mode hors ligne : aucun téléchargement."), "genre": "huggingface"}
        return {
            "possible": True,
            "raison": _t("Les modèles se trouvent sur Hugging Face, au format GGUF."),
            "genre": "huggingface",
        }

    def chercher_modeles(self, terme, http_json=None):
        """Return the Hugging Face GGUF repositories that match (the most downloaded first)."""
        terme = re.sub(r"[^\w.\- ]", "", str(terme or ""))[:60].strip()
        if not terme:
            raise EngineError(_t("Écris le nom d'un modèle à chercher (par exemple qwen3 ou gemma)."))
        url = (
            API_HF
            + "?"
            + urllib.parse.urlencode(
                {"search": terme, "filter": "gguf", "sort": "downloads", "direction": "-1", "limit": "15"}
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

    def fichiers_du_depot(self, repo, http_json=None):
        """Return the .gguf files of a repository, with their size.

        Pieces of a split model, image projectors and the importance matrix ".imatrix.gguf" are left out.
        """
        if not RE_REPO.match(str(repo or "")):
            raise EngineError(_t("Nom de dépôt invalide (attendu : auteur/nom)."))
        try:
            listing = (http_json or _http_json)(f"{API_HF}/{repo}/tree/main")
        except offline.OfflineError:
            raise
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise EngineError(_t("Hugging Face ne répond pas : {}").format(error)) from error
        files = []
        for entry in listing:
            path = str(entry.get("path", ""))
            if (
                entry.get("type") == "file"
                and RE_FILE.match(path)
                and not RE_SHARD.search(path)
                and "mmproj" not in path.lower()
                and "imatrix" not in path.lower()
            ):
                files.append(
                    {"fichier": path, "taille": int((entry.get("lfs") or {}).get("size") or entry.get("size") or 0)}
                )
        return sorted(files, key=lambda item: item["taille"])

    def telecharger_modele(self, repo, fichier, progression, telecharger=None):
        """Download a GGUF file from Hugging Face into the models folder and return the model name."""
        if not self.telechargeable()["possible"]:
            raise EngineError(self.telechargeable()["raison"])
        if not RE_REPO.match(str(repo or "")) or not RE_FILE.match(str(fichier or "")) or ".." in str(fichier):
            raise EngineError(_t("Dépôt ou fichier invalide."))
        from .. import ollama_client

        name = fichier.replace("/", "_")
        destination = self.dossier_modeles() / name
        url = f"https://huggingface.co/{repo}/resolve/main/{urllib.parse.quote(fichier)}"
        try:
            (telecharger or ollama_client.download_file)(url, destination, progression, taille_min=1_000_000)
        except (RuntimeError, OSError) as error:
            raise EngineError(str(error)) from error
        return destination.with_suffix("").name

    def supprimer_modele(self, nom):
        """Delete a model: a file of the models folder, or one downloaded from the Ollama library (never Ollama's own)."""
        shared = self.partages().get(str(nom))
        if shared is not None and not (self.dossier_modeles() / (str(nom) + ".gguf")).is_file():
            if shared.get("origine") == "ollama":
                raise EngineError(
                    _t(
                        "« {} » appartient à Ollama : supprime-le depuis Ollama (llama.cpp ne fait que le lire)."
                    ).format(nom)
                )
            from .. import ollama_registry

            with SERVER["verrou"]:
                if SERVER["modele"] == nom:
                    self.arreter()
            ollama_registry.remove(str(nom), self.bibliotheque())
            SHARED_CACHE.clear()
            return
        model_file = self._model_file(nom)
        with SERVER["verrou"]:
            if SERVER["modele"] == nom:
                self.arreter()
        model_file.unlink()
