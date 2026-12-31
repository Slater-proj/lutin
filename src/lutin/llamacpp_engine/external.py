"""`ExternalEngine`: any other OpenAI-compatible server, reached by its address.

Its subclasses are the servers Lutin installs and starts itself (ExLlamaV3, LM Studio, Colibri; ADR 0020).
"""

import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import zipfile
from pathlib import Path

from .. import engines
from ..i18n import t as _t
from ..openai_engine import OpenAIEngine
from .common import EngineError, free_space
from .config_file import read_config, section
from .managed_servers import ManagedServerActionsMixin


class ExternalEngine(ManagedServerActionsMixin, OpenAIEngine):
    """Another OpenAI-compatible server (vLLM, Strata, ik_llama.cpp, a remote llama-server...).

    It takes an address and, if needed, a key. Lutin installs nothing, it only connects. Its subclasses
    (`ManagedServerEngine`) are the servers Lutin installs and starts itself: their `serveur` is fixed (ADR 0020).
    """

    id = engines.OPENAI
    name = "Autre serveur (compatible OpenAI)"
    editable_address = True
    bills = True  # its address may be the one of a paid service: only the person knows
    # "": a server reached by its address alone; otherwise one of `engines.MANAGED_SERVERS`.
    serveur = ""

    @property
    def description(self):
        """The text shown on the engine card."""
        if self.is_exllamav3_chosen():
            return _t(
                "ExLlamaV3, installé et lancé par Lutin à travers TabbyAPI (son serveur officiel), sur cette machine, avec une carte NVIDIA. Les modèles (format EXL3) se téléchargent depuis l'onglet Modèles."
            )
        if self.is_lmstudio_chosen():
            return _t(
                "LM Studio, installé et lancé par Lutin sans son interface (son démon « llmster »), sur cette machine. Les modèles se téléchargent depuis l'onglet Modèles."
            )
        if self.is_colibri_chosen():
            return _t(
                "Colibri, installé et lancé par Lutin sur cette machine (expérimental). Son modèle se télécharge depuis l'onglet Modèles."
            )
        return _t(
            "Tout serveur qui parle l'interface OpenAI : vLLM, Strata, ik_llama.cpp, un llama-server sur un autre ordinateur… Tu donnes son adresse ; il gère ses modèles lui-même. ExLlamaV3, LM Studio et Colibri, que Lutin sait installer, ont chacun leur carte."
        )

    @property
    def strengths(self):
        """The strengths shown on the engine card."""
        if self.is_exllamav3_chosen():
            return (
                _t(
                    "Très rapide sur une carte NVIDIA, avec des modèles très compressés (EXL3) qui gardent leur qualité."
                ),
                _t(
                    "Installation, démarrage, arrêt, mise à jour et téléchargement de modèles depuis Lutin ; il n'écoute que sur cette machine (127.0.0.1)."
                ),
            )
        if self.is_lmstudio_chosen():
            return (
                _t(
                    "Installation, démarrage, arrêt, mise à jour et téléchargement de modèles depuis Lutin, avec l'installeur officiel de LM Studio."
                ),
                _t("Il n'écoute que sur cette machine (127.0.0.1)."),
            )
        if self.is_colibri_chosen():
            return (
                _t(
                    "Installation, mise à jour, suppression, démarrage et arrêt depuis Lutin, avec somme SHA-256 vérifiée."
                ),
                _t("Il n'écoute que sur cette machine (127.0.0.1)."),
            )
        return (
            _t("Universel : s'adapte à n'importe quel serveur de ce genre, sur cette machine ou sur le réseau."),
            _t("Lutin n'installe ni ne démarre rien : le serveur reste maître de ses réglages."),
        )

    @property
    def weaknesses(self):
        """The weaknesses shown on the engine card."""
        if self.is_exllamav3_chosen():
            return (
                _t(
                    "Carte NVIDIA obligatoire ; l'installation télécharge plusieurs Go (torch) dans un environnement Python dédié."
                ),
                _t(
                    "Lutin n'a pas essayé cette intégration sur une vraie carte NVIDIA ; TabbyAPI est un projet communautaire en évolution rapide."
                ),
            )
        if self.is_lmstudio_chosen():
            return (
                _t(
                    "Lutin lance l'installeur officiel de LM Studio (lmstudio.ai) sans l'avoir testé sur une vraie installation."
                ),
                _t("Lutin ne le désinstalle pas : ses modèles sont dans son dossier (~/.lmstudio)."),
            )
        if self.is_colibri_chosen():
            return (
                _t("Moteur jeune : le démarrage avec un vrai modèle n'a pas été vérifié avec Lutin."),
                _t("Il demande un modèle préparé par Colibri (plusieurs dizaines de Go) : Lutin ne le télécharge pas."),
            )
        return (
            _t("Lutin ne peut ni installer, ni démarrer, ni mettre à jour ce serveur, ni lui télécharger de modèle."),
            _t("Selon le serveur, les appels d'outils ou les images peuvent ne pas fonctionner."),
        )

    def config(self):
        """Return the settings section of this engine."""
        return section(read_config(), self.id)

    # -- Colibri: installed and started by Lutin (on this machine, 127.0.0.1)
    def is_colibri_chosen(self):
        """Tell whether this engine is Colibri."""
        return self.serveur == engines.COLIBRI

    def colibri_port(self):
        """Return the port Colibri listens on (the setting when valid, else the default)."""
        from .. import colibri

        try:
            port = int(self.config().get("port_colibri") or 0)
        except (TypeError, ValueError):
            port = 0
        return port if 1024 <= port <= 65535 else colibri.DEFAULT_PORT

    # -- LM Studio: installed and started by Lutin without its interface (llmster daemon + lms command), on this machine
    # only
    def is_lmstudio_chosen(self):
        """Tell whether this engine is LM Studio."""
        return self.serveur == engines.LMSTUDIO

    def lmstudio_port(self):
        """Return the port LM Studio listens on (the setting when valid, else the default)."""
        from .. import lmstudio

        try:
            port = int(self.config().get("port_lmstudio") or 0)
        except (TypeError, ValueError):
            port = 0
        return port if 1024 <= port <= 65535 else lmstudio.DEFAULT_PORT

    # -- ExLlamaV3: installed and started by Lutin through TabbyAPI (dedicated Python environment), on this machine
    # only, NVIDIA card
    def is_exllamav3_chosen(self):
        """Tell whether this engine is ExLlamaV3."""
        return self.serveur == engines.EXLLAMAV3

    def load_is_known(self):
        """Tell whether the server says which model it has loaded.

        TabbyAPI does (GET /v1/model); the other servers of this card do not.
        """
        return self.is_exllamav3_chosen()

    def in_memory(self, model):
        """Tell whether the model is in memory (ExLlamaV3 loads it at the first request).

        As long as none is made, or while the server is stopped, nothing is in memory.
        """
        if not self.is_exllamav3_chosen():
            return super().in_memory(model)
        try:
            loaded = self._json("/model", None, 3)
        except (urllib.error.URLError, OSError, ValueError):
            # Stopped, or "no model loaded" (TabbyAPI then answers with an error).
            return None
        return {"taille": 0, "vram": 0} if str(loaded.get("id") or "") == str(model) else None

    def reserved_cache(self, model, ctx):
        """Return the bytes of video memory the cache reserves for this model and context.

        TabbyAPI reserves `cache_size` in Q8 at load time, on the card alone: without this count, the guard let a 27B of
        16.5 GB load into 18 GB free, and TabbyAPI answered "Insufficient VRAM in split for model and cache".
        """
        if not self.is_exllamav3_chosen() or not model or not ctx or Path(str(model)).name != str(model):
            return 0
        from .. import exllamav3, kv_cache, model_fit

        kv = kv_cache.of_folder(exllamav3.folder_models(self._folders()) / str(model)) or model_fit.DEFAULT_KV_MB_PER_1K
        return int(kv * (int(ctx) / 1000) / 1024 * 0.5 * 1024**3)

    def exllamav3_port(self):
        """Return the port TabbyAPI listens on (the setting when valid, else the default)."""
        from .. import exllamav3

        try:
            port = int(self.config().get("port_exllamav3") or 0)
        except (TypeError, ValueError):
            port = 0
        return port if 1024 <= port <= 65535 else exllamav3.DEFAULT_PORT

    def _exllamav3(self):
        """Return {tabby, lib} if ExLlamaV3 is installed by Lutin, else None."""
        from .. import exllamav3

        return exllamav3.installed(self._folders()) if engines.CONTEXT["donnees"]() else None

    def _start_after_install(self, progression, total, name, start, patience):
        """Start a server that has just been installed, so the user is not left to guess a "Start" button.

        A failure does not undo the installation: it is reported.
        """
        progression(_t("Étape {}/{} : démarrage de {} ({})…").format(total, total, name, patience), total - 1, total)
        try:
            start()
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            progression(
                "⚠ "
                + _t("{} est installé, mais il ne démarre pas : {} — clique sur « Démarrer » pour réessayer.").format(
                    name, str(error).splitlines()[0][:160]
                ),
                total,
                total,
            )
            return
        progression(_t("Installé et démarré : {}.").format(name), total, total)

    def _context_length(self):
        """Return the conversation length of Lutin's settings (in tokens).

        TabbyAPI reserves only that much video memory, not the maximum length of the model.
        """
        try:
            from .. import core as _m

            return int(_m.settings().get("num_ctx") or 0)
        except Exception:  # noqa: BLE001  (unreadable settings: the cautious value of exllamav3.py)
            return 0

    def _lmstudio(self):
        """Return the path of the `lms` command if LM Studio (or its daemon) is installed, else None."""
        from .. import lmstudio

        return lmstudio.lms_path()

    def colibri_model(self):
        """Return the model folder of Colibri: the setting, else the one `coli setup` prepared."""
        from .. import colibri

        return str(self.config().get("modele_colibri") or "") or colibri.model_of_setup()

    def _folders(self):
        folders = {"donnees": engines.CONTEXT["donnees"]()}
        chosen = self.config().get("dossier_modeles") if self.is_exllamav3_chosen() else None
        if chosen:
            folders["modeles"] = chosen
        return folders

    def folder_info(self):
        """Return the same lines as for Ollama and llama.cpp: where the server managed by Lutin is installed and where its models are.

        It is {} when the chosen server is not managed by Lutin. The installation folder is chosen once for all engines
        ("Engines folder"); the models folder, engine by engine when possible.
        """
        free = free_space
        folders = self._folders()
        if self.is_exllamav3_chosen():
            from .. import exllamav3

            current, models_folder = exllamav3.folder(folders), exllamav3.folder_models(folders)
            return {
                "actuel": str(current),
                "propose": "",
                "defaut": str(current),
                "personnalise": False,
                "libre_go": {"actuel": free(current), "propose": None, "defaut": free(current)},
                "installe": self._exllamav3() is not None,
                "modifiable": False,
                "par": "moteurs",
                "modeles": {
                    "actuel": str(models_folder),
                    "libre_go": free(models_folder),
                    "modifiable": True,
                    "personnalise": bool(self.config().get("dossier_modeles")),
                },
            }
        if self.is_colibri_chosen():
            from .. import colibri

            current, models_folder = colibri.folder_colibri(folders), colibri.folder_models(folders)
            return {
                "actuel": str(current),
                "propose": "",
                "defaut": str(current),
                "personnalise": False,
                "libre_go": {"actuel": free(current), "propose": None, "defaut": free(current)},
                "installe": self._colibri() is not None,
                "modifiable": False,
                "par": "moteurs",
                "modeles": {
                    "actuel": str(models_folder),
                    "libre_go": free(models_folder),
                    "modifiable": False,
                    "personnalise": False,
                },
            }
        if self.is_lmstudio_chosen():
            current = Path.home() / ".lmstudio"
            return {
                "actuel": str(current),
                "propose": "",
                "defaut": str(current),
                "personnalise": False,
                "libre_go": {"actuel": free(current), "propose": None, "defaut": free(current)},
                "installe": self._lmstudio() is not None,
                "modifiable": False,
                "par": "programme",
                "modeles": {
                    "actuel": str(current / "models"),
                    "libre_go": free(current / "models"),
                    "modifiable": False,
                    "personnalise": False,
                },
            }
        return {}

    def stop_managed(self):
        """Stop the server managed by Lutin that is currently chosen (Colibri, LM Studio or ExLlamaV3), if it runs.

        Returns True if something was stopped.
        """
        if not (
            self.is_colibri_chosen() or self.is_lmstudio_chosen() or self.is_exllamav3_chosen()
        ) or not OpenAIEngine.is_active(self):
            return False
        if self.is_exllamav3_chosen():
            from .. import exllamav3

            exllamav3.stop(self._folders())
        elif self.is_lmstudio_chosen():
            from .. import lmstudio

            if not lmstudio.stop():
                raise EngineError(_t("LM Studio n'a pas confirmé son arrêt."))
        else:
            self._stop_colibri()
        return True

    def _colibri(self):
        """Return (version, folder of coli) if Colibri is installed by Lutin, else None."""
        from .. import colibri

        return colibri.installed(self._folders()) if engines.CONTEXT["donnees"]() else None

    def version(self):
        """Return the installed version of the managed server ("" when unknown or not managed)."""
        if self.is_exllamav3_chosen():
            installed = self._exllamav3()
            return (installed["lib"] or installed["tabby"][:7]) if installed else ""
        found = self._colibri() if self.is_colibri_chosen() else None
        return found[0] if found else ""

    def address(self):
        """Return the address of the server (fixed and local for the managed ones)."""
        if self.is_exllamav3_chosen():
            return f"http://127.0.0.1:{self.exllamav3_port()}/v1"
        if self.is_lmstudio_chosen():
            return f"http://127.0.0.1:{self.lmstudio_port()}/v1"
        if self.is_colibri_chosen():
            return f"http://127.0.0.1:{self.colibri_port()}/v1"
        return self.config().get("url", "")

    def api_key(self):
        """Return the access key of the server."""
        return self.config().get("cle", "")

    def status(self):
        """Return the state of the server as the page shows it (installed, running, detail, mode)."""
        if self.is_exllamav3_chosen():
            installed = self._exllamav3()
            active = OpenAIEngine.is_active(self)
            if active:
                detail = _t("ExLlamaV3 répond sur {}").format(self.address())
            elif installed:
                detail = _t("ExLlamaV3 est installé mais son serveur est arrêté : démarre-le.")
            else:
                detail = _t("ExLlamaV3 n'est pas installé.")
            return {
                "installe": bool(installed) or active,
                "actif": active,
                "version": self.version(),
                "detail": detail,
                "mode": "gere",
                "installe_par_lutin": bool(installed),
            }
        if self.is_lmstudio_chosen():
            lms_path = self._lmstudio()
            active = OpenAIEngine.is_active(self)
            if active:
                detail = _t("LM Studio répond sur {}").format(self.address())
            elif lms_path:
                detail = _t("LM Studio est installé mais son serveur est arrêté : démarre-le.")
            else:
                detail = _t("LM Studio n'est pas installé.")
            return {
                "installe": bool(lms_path) or active,
                "actif": active,
                "version": "",
                "detail": detail,
                "mode": "gere",
                "installe_par_lutin": bool(lms_path),
            }
        if self.is_colibri_chosen():
            found = self._colibri()
            active = OpenAIEngine.is_active(self)
            if active:
                detail = _t("Colibri répond sur {}").format(self.address())
            elif found:
                detail = _t("Colibri est installé mais arrêté : indique le dossier de son modèle puis démarre-le.")
            else:
                detail = _t("Colibri n'est pas installé.")
            return {
                "installe": bool(found) or active,
                "actif": active,
                "version": found[0] if found else "",
                "detail": detail,
                "mode": "gere",
                "installe_par_lutin": bool(found),
            }
        if not self.address():
            return {
                "installe": True,
                "actif": False,
                "version": "",
                "detail": _t("Aucune adresse : indique celle du serveur ci-dessous."),
                "mode": "externe",
            }
        active = OpenAIEngine.is_active(self)
        return {
            "installe": True,
            "actif": active,
            "version": "",
            "detail": _t("Connecté à {}").format(self.address())
            if active
            else _t("Le serveur {} ne répond pas.").format(self.address()),
            "mode": "externe",
        }

    def actions(self):
        """Return, for each action, whether it is possible and why."""
        if self.is_exllamav3_chosen():
            return self._actions_exllamav3()
        if self.is_lmstudio_chosen():
            return self._actions_lmstudio()
        if not self.is_colibri_chosen():
            reason = _t(
                "Sans objet : Lutin ne gère pas ce serveur. ExLlamaV3, LM Studio et Colibri, qu'il sait installer, ont chacun leur carte."
            )
            return {a: {"possible": False, "raison": reason} for a in engines.ACTIONS}
        found = self._colibri() is not None
        offline_mode = engines.CONTEXT["hors_ligne"]()
        active = OpenAIEngine.is_active(self)
        model = self.colibri_model()
        model_ok = bool(model) and Path(model).is_dir()
        missing_text = _t("Colibri n'est pas installé.")
        network_text = _t("Mode hors ligne : aucun téléchargement.") if offline_mode else ""
        if not found:
            start_reason = missing_text
        elif active:
            start_reason = _t("Il tourne déjà.")
        elif not model:
            start_reason = _t("Prépare d'abord un modèle : onglet Modèles, carte Colibri.")
        elif not model_ok:
            start_reason = _t("Le dossier du modèle n'existe pas : {}").format(model)
        else:
            start_reason = _t("Lance Colibri sur cette machine seulement (127.0.0.1), avec le modèle réglé ci-dessous.")
        return {
            "installer": {
                "possible": not found and not offline_mode,
                "raison": network_text
                or (
                    _t("Déjà installé.")
                    if found
                    else _t("Télécharge l'archive officielle de Colibri et vérifie sa somme SHA-256.")
                ),
            },
            "mettre_a_jour": {
                "possible": found and not offline_mode,
                "raison": network_text
                or (
                    _t("Installe la dernière version de Colibri ; ton dossier de modèle est gardé.")
                    if found
                    else missing_text
                ),
            },
            "desinstaller": {
                "possible": found,
                "raison": _t("Arrête et supprime le programme Colibri (ton modèle reste où il est).")
                if found
                else missing_text,
            },
            "reinstaller": {
                "possible": found and not offline_mode,
                "raison": network_text
                or (_t("Télécharge de nouveau la dernière version de Colibri.") if found else missing_text),
            },
            "demarrer": {"possible": found and not active and model_ok, "raison": start_reason},
            "arreter": {
                "possible": active,
                "raison": _t("Arrête Colibri et libère la mémoire.") if active else _t("Il n'est pas démarré."),
            },
        }

    def perform(self, action, progress):
        """Carry out an action (install, update, uninstall, start, stop, download...) on the managed server."""
        if self.is_exllamav3_chosen():
            return self._run_exllamav3(action, progress)
        if self.is_lmstudio_chosen():
            return self._run_lmstudio(action, progress)
        if not self.is_colibri_chosen():
            raise EngineError(_t("Action impossible : Lutin ne gère pas ce serveur."))
        from .. import colibri

        folders = self._folders()
        try:
            if action in ("installer", "mettre_a_jour", "reinstaller"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                progress(_t("Recherche de la dernière version de Colibri…"), 0, 0)
                current = self._colibri()
                if action == "reinstaller" and current:
                    shutil.rmtree(colibri.folder_colibri(folders) / ("v" + current[0]), ignore_errors=True)
                version, _ = colibri.install(folders=folders, dire=lambda text: progress(text, 0, 0))
                progress(_t("Installé : Colibri {}.").format(version), 1, 1)
            elif action == "desinstaller":
                if OpenAIEngine.is_active(self):
                    self._stop_colibri()
                shutil.rmtree(colibri.folder_colibri(folders), ignore_errors=True)
            elif action.startswith("preparer:"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                progress(_t("Colibri prépare le modèle…"), 0, 0)
                colibri.prepare(
                    action.split(":", 1)[1],
                    self.colibri_port(),
                    folders,
                    lambda text: progress(text, 0, 0),
                    annule=lambda: bool(engines.TASKS.get(self.id, {}).get("annule")),
                )
                progress(_t("Modèle prêt : Colibri répond sur le port {}.").format(self.colibri_port()), 1, 1)
            elif action == "demarrer":
                progress(_t("Démarrage de Colibri (le chargement du modèle peut être long)…"), 0, 0)
                colibri.start(self.colibri_model(), self.colibri_port(), folders=folders)
            elif action == "arreter":
                self._stop_colibri()
            else:
                raise EngineError(_t("Action impossible avec ce serveur."))
        except EngineError:
            raise
        except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError, zipfile.BadZipFile) as error:
            raise EngineError(str(error)) from error

    def delete_model(self, name):
        """Delete a model downloaded by a server Lutin manages (ExLlamaV3, LM Studio, Colibri).

        A running server may hold the file: the deletion is then refused, with the steps to follow.
        """
        if not (self.is_exllamav3_chosen() or self.is_lmstudio_chosen() or self.is_colibri_chosen()):
            raise EngineError(_t("Ce serveur gère ses modèles lui-même."))
        server_name = (
            "ExLlamaV3" if self.is_exllamav3_chosen() else ("LM Studio" if self.is_lmstudio_chosen() else "Colibri")
        )
        try:
            if self.is_exllamav3_chosen():
                from .. import exllamav3

                for attempt in range(6):
                    try:
                        exllamav3.remove_model(name, self._folders())
                        break
                    # The server holds the model open: stop it (the user confirmed the deletion) and retry for a few
                    # seconds; nothing is touched as long as it fails.
                    except PermissionError:
                        if attempt == 0 and OpenAIEngine.is_active(self):
                            exllamav3.stop(self._folders())
                        if attempt == 5:
                            raise
                        time.sleep(1)
            elif self.is_lmstudio_chosen():
                from .. import lmstudio

                lmstudio.remove_model(name)
            else:
                from .. import colibri

                if OpenAIEngine.is_active(self):
                    # Colibri reads its model from disk: stopped before being erased.
                    self._stop_colibri()
                colibri.remove_model(name, self._folders())
        except PermissionError:
            raise EngineError(
                _t("Le modèle est utilisé : arrête {} (bouton « Arrêter »), puis supprime-le.").format(server_name)
            ) from None
        except (ValueError, OSError) as error:
            raise EngineError(str(error)) from error

    def _stop_colibri(self):
        from .. import colibri

        if not colibri.stop(self.colibri_port(), folders=self._folders()):
            raise EngineError(_t("Colibri n'a pas confirmé son arrêt : regarde son journal."))

    def downloadable(self):
        """Tell whether models can be downloaded here (never: an external server manages its own)."""
        return {"possible": False, "raison": _t("Un serveur externe gère ses modèles lui-même."), "genre": "aucun"}

    def grid(self):
        """Return the capability grid of this engine (what is native, adapted, untested or missing)."""
        return {
            "discuter": ("natif", ""),
            "flux": ("natif", ""),
            "arret": ("natif", _t("La connexion est coupée : le serveur arrête de générer.")),
            "outils": ("non_teste", _t("Dépend du serveur.")),
            "reflexion": ("non_teste", _t("Dépend du serveur.")),
            "vision": ("non_teste", _t("Dépend du serveur et du modèle.")),
            "embeddings": ("non_teste", _t("Dépend du serveur.")),
            "plusieurs_modeles": ("non_teste", _t("Dépend du serveur.")),
            "telechargement": ("adapte", _t("Depuis Hugging Face (modèles EXL3), par Lutin."))
            if self.is_exllamav3_chosen()
            else (
                ("adapte", _t("Depuis Hugging Face (modèles GGUF), par Lutin."))
                if self.is_lmstudio_chosen()
                else (
                    ("adapte", _t("Colibri prépare et télécharge ses modèles."))
                    if self.is_colibri_chosen()
                    else ("non", _t("Le serveur gère ses modèles lui-même."))
                )
            ),
            "installation": (
                "non_teste",
                _t("Lutin installe et lance Colibri ; le démarrage avec un vrai modèle n'est pas vérifié."),
            )
            if self.is_colibri_chosen()
            else (
                (
                    "non_teste",
                    _t("Lutin installe et lance ExLlamaV3 (TabbyAPI) ; pas essayé sur une vraie carte NVIDIA."),
                )
                if self.is_exllamav3_chosen()
                else (
                    (
                        "non_teste",
                        _t("Lutin lance l'installeur officiel de LM Studio ; pas essayé sur une vraie installation."),
                    )
                    if self.is_lmstudio_chosen()
                    else ("non", _t("Lutin n'installe pas ce serveur."))
                )
            ),
        }


class ManagedServerEngine(ExternalEngine):
    """An OpenAI-compatible server that Lutin installs, starts and feeds with models itself, on this machine only.

    It listens on 127.0.0.1 and is an engine in its own right, with its own card (ADR 0020). Its address cannot be
    set: it comes from its port.
    """

    editable_address = False


class ExLlamaV3Engine(ManagedServerEngine):
    """The managed ExLlamaV3 server (through TabbyAPI)."""

    id = serveur = engines.EXLLAMAV3
    name = "ExLlamaV3"

    def compatibility(self):
        """Return (possible, reason): whether this engine can run here (it needs a Python TabbyAPI supports)."""
        possible, raison = super().compatibility()
        from .. import exllamav3

        if possible and not exllamav3.python_compatible():
            return False, _t("Python {}.{} n'est pas pris en charge par TabbyAPI (3.10 à 3.14).").format(
                *sys.version_info[:2]
            )
        return possible, raison


class LMStudioEngine(ManagedServerEngine):
    """The managed LM Studio server (llmster daemon)."""

    id = serveur = engines.LMSTUDIO
    name = "LM Studio"


class ColibriEngine(ManagedServerEngine):
    """The managed Colibri server (experimental)."""

    id = serveur = engines.COLIBRI
    name = "Colibri"
