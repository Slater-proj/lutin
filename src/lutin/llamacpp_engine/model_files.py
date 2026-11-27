"""The models of llama.cpp: the models read from Ollama or downloaded from its library, the GGUF files searched,
downloaded and deleted on Hugging Face."""

import re
import time
import urllib.error
import urllib.parse

from .. import engines
from .. import offline as _offline
from ..i18n import t as _t
from .common import API_HF, RE_FILE, RE_REPO, RE_SHARD, SERVER, SHARED_CACHE, EngineError, _http_json


class LlamaCppModelFilesMixin:
    """The models of `LlamaCppEngine`: GGUF files from Hugging Face and the models shared with Ollama."""

    def partages(self):
        """Les modèles utilisables par leur nom d'Ollama (`qwen3:8b`) : ceux qu'Ollama a déjà téléchargés (lus sur place, `origine` « ollama ») et ceux que Lutin a téléchargés pour llama.cpp depuis la même
        bibliothèque (`origine` « lutin »). {nom: {fichier, taille, projecteur, origine}}. Les modèles d'OLLAMA ne sont pas lus sous Docker (autre conteneur), ni avec un serveur externe, ni si l'utilisateur a
        coupé le partage (réglage `partager_ollama`) ; ceux que LUTIN télécharge pour llama.cpp sont toujours listés, Docker compris (sinon un modèle téléchargé n'apparaissait jamais). Relu au plus toutes les
        10 secondes (la page interroge souvent)."""
        if self.externe():
            return {}
        docker = engines.CONTEXT["en_docker"]()
        dossier = (
            None
            if docker
            else (engines.CONTEXT["dossier_ollama"]() if self.config().get("partager_ollama") is not False else None)
        )
        cle = (str(dossier or ""), str(self.bibliotheque()))
        cache = SHARED_CACHE
        if cache.get("cle") == cle and time.time() - cache.get("quand", 0) < 10:
            return cache["modeles"]
        from .. import ollama_shared_models

        lus = (
            {n: dict(v, origine="ollama") for n, v in ollama_shared_models.read_shared(dossier).items()}
            if dossier
            else {}
        )
        lus.update(
            {n: dict(v, origine="lutin") for n, v in ollama_shared_models.read_shared(self.bibliotheque()).items()}
        )
        cache.update(cle=cle, quand=time.time(), modeles=lus)
        return lus

    def telecharger_ollama(self, modele, progression):
        """Télécharge un modèle de la bibliothèque d'Ollama (n'importe lequel : officiel ou de la communauté) pour llama.cpp, sans Ollama."""
        if self.externe():
            raise EngineError(_t("Un serveur externe gère ses modèles lui-même."))
        if engines.CONTEXT["hors_ligne"]():
            raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
        from .. import ollama_registry

        ollama_registry.download(modele, self.bibliotheque(), progression)
        SHARED_CACHE.clear()

    # -- les modèles (fichiers GGUF)
    def telechargeable(self):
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
        """Les dépôts GGUF de Hugging Face qui correspondent (les plus téléchargés d'abord)."""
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
            lus = (http_json or _http_json)(url)
        except _offline.OfflineError:
            raise
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise EngineError(_t("Hugging Face ne répond pas : {}").format(e))
        return [
            {"id": m.get("id", ""), "telechargements": int(m.get("downloads") or 0), "likes": int(m.get("likes") or 0)}
            for m in lus
            if RE_REPO.match(str(m.get("id", "")))
        ]

    def fichiers_du_depot(self, repo, http_json=None):
        """Les fichiers .gguf d'un dépôt (hors morceaux d'un modèle coupé, projecteurs d'images et matrice d'importance « .imatrix.gguf »), avec leur taille."""
        if not RE_REPO.match(str(repo or "")):
            raise EngineError(_t("Nom de dépôt invalide (attendu : auteur/nom)."))
        try:
            lus = (http_json or _http_json)(f"{API_HF}/{repo}/tree/main")
        except _offline.OfflineError:
            raise
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise EngineError(_t("Hugging Face ne répond pas : {}").format(e))
        sortie = []
        for f in lus:
            chemin = str(f.get("path", ""))
            if (
                f.get("type") == "file"
                and RE_FILE.match(chemin)
                and not RE_SHARD.search(chemin)
                and "mmproj" not in chemin.lower()
                and "imatrix" not in chemin.lower()
            ):
                sortie.append(
                    {"fichier": chemin, "taille": int((f.get("lfs") or {}).get("size") or f.get("size") or 0)}
                )
        return sorted(sortie, key=lambda x: x["taille"])

    def telecharger_modele(self, repo, fichier, progression, telecharger=None):
        if not self.telechargeable()["possible"]:
            raise EngineError(self.telechargeable()["raison"])
        if not RE_REPO.match(str(repo or "")) or not RE_FILE.match(str(fichier or "")) or ".." in str(fichier):
            raise EngineError(_t("Dépôt ou fichier invalide."))
        from .. import ollama_client

        nom = fichier.replace("/", "_")
        destination = self.dossier_modeles() / nom
        url = f"https://huggingface.co/{repo}/resolve/main/{urllib.parse.quote(fichier)}"
        try:
            (telecharger or ollama_client.download_file)(url, destination, progression, taille_min=1_000_000)
        except (RuntimeError, OSError) as e:
            raise EngineError(str(e))
        return destination.with_suffix("").name

    def supprimer_modele(self, nom):
        commun = self.partages().get(str(nom))
        if commun is not None and not (self.dossier_modeles() / (str(nom) + ".gguf")).is_file():
            if commun.get("origine") == "ollama":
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
        f = self._fichier_modele(nom)
        with SERVER["verrou"]:
            if SERVER["modele"] == nom:
                self.arreter()
        f.unlink()
