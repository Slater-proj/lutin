"""The actions of the managed servers ExLlamaV3 and LM Studio (install, update, start, stop, uninstall).

It also holds how `ExternalEngine` carries them out (ADR 0020).
"""

import subprocess
import sys

from .. import engines
from ..i18n import t as _t
from ..openai_engine import OpenAIEngine
from .common import EngineError


class ManagedServerActionsMixin:
    """The actions (install, start, stop...) of the servers Lutin installs itself: ExLlamaV3 and LM Studio."""

    def _actions_exllamav3(self):
        from .. import exllamav3

        installed = self._exllamav3() is not None
        offline_mode = engines.CONTEXT["hors_ligne"]()
        active = OpenAIEngine.is_active(self)
        missing_text = _t("ExLlamaV3 n'est pas installé.")
        network_text = _t("Mode hors ligne : aucun téléchargement.") if offline_mode else ""
        obstacle = ""
        if engines.CONTEXT["en_docker"]():
            obstacle = _t(
                "Impossible dans Docker : pas de carte graphique ni d'environnement Python dédié dans le conteneur."
            )
        elif not exllamav3.python_compatible():
            obstacle = _t("Python {}.{} n'est pas pris en charge par TabbyAPI (3.10 à 3.14).").format(
                *sys.version_info[:2]
            )
        else:
            try:
                makers = {gpu.fabricant for gpu in (getattr(engines.CONTEXT["profil"](), "gpus", None) or [])}
            except Exception:  # noqa: BLE001  (unreadable profile: let it try)
                makers = {"nvidia"}
            if "nvidia" not in makers:
                obstacle = _t("Il faut une carte graphique NVIDIA : aucune n'a été détectée.")
        can_install = not installed and not offline_mode and not obstacle
        return {
            "installer": {
                "possible": can_install,
                "raison": obstacle
                or network_text
                or (
                    _t("Déjà installé.")
                    if installed
                    else _t(
                        "Télécharge TabbyAPI (GitHub) et installe ses dépendances dans un environnement Python dédié : plusieurs Go (torch), compte quelques minutes."
                    )
                ),
            },
            "mettre_a_jour": {
                "possible": installed and not offline_mode,
                "raison": network_text
                or (
                    _t("Récupère le dernier code de TabbyAPI et met à jour ExLlamaV3 ; tes modèles sont gardés.")
                    if installed
                    else missing_text
                ),
            },
            "desinstaller": {
                "possible": installed,
                "raison": _t(
                    "Arrête TabbyAPI et supprime le programme et son environnement ; tes modèles téléchargés restent où ils sont."
                )
                if installed
                else missing_text,
            },
            "reinstaller": {
                "possible": installed and not offline_mode,
                "raison": network_text
                or (_t("Refait l'installation de TabbyAPI et de ses dépendances.") if installed else missing_text),
            },
            "demarrer": {
                "possible": installed and not active,
                "raison": _t("Il tourne déjà.")
                if active
                else (
                    _t(
                        "Lance TabbyAPI sur cette machine seulement (127.0.0.1) ; le premier démarrage peut durer quelques minutes."
                    )
                    if installed
                    else missing_text
                ),
            },
            "arreter": {
                "possible": active,
                "raison": _t("Arrête TabbyAPI et libère la mémoire de la carte graphique.")
                if active
                else _t("Il n'est pas démarré."),
            },
        }

    def _run_exllamav3(self, action, progression):
        from .. import exllamav3

        def cancelled():
            return bool(engines.TASKS.get(self.id, {}).get("annule"))

        folders = self._folders()
        try:
            if action in ("installer", "mettre_a_jour", "reinstaller"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                if self.is_exllamav3_chosen() and OpenAIEngine.is_active(self):
                    # A running program is not replaced.
                    exllamav3.stop(folders)
                # The installation steps, then the start: a bar that really moves.
                progress = {"fait": 0, "total": exllamav3.INSTALL_STEPS + 1}
                progression(_t("Installation d'ExLlamaV3 (TabbyAPI)…"), 0, progress["total"])
                installed_info = exllamav3.install(
                    folders,
                    self.exllamav3_port(),
                    lambda text: progression(text, progress["fait"], progress["total"]),
                    annule=cancelled,
                    etape=lambda n, total: progress.update(fait=n - 1),
                    contexte=self._context_length(),
                )
                self._start_after_install(
                    progression,
                    progress["total"],
                    "ExLlamaV3 " + (installed_info["lib"] or installed_info["tabby"][:7]),
                    lambda: exllamav3.start(self.exllamav3_port(), folders, contexte=self._context_length()),
                    _t("le premier démarrage charge torch : une à deux minutes"),
                )
            elif action == "desinstaller":
                exllamav3.uninstall(folders)
            elif action == "demarrer":
                progression(_t("Démarrage d'ExLlamaV3 (le premier démarrage peut être long)…"), 0, 0)
                exllamav3.start(self.exllamav3_port(), folders, contexte=self._context_length())
            elif action == "arreter":
                exllamav3.stop(folders)
            elif action.startswith("telecharger:"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                repository, _, revision = action.split(":", 1)[1].partition("@")
                advance = {"fait": 0, "total": 0}
                progression(_t("Téléchargement de {}…").format(repository), 0, 0)
                exllamav3.download_model(
                    repository,
                    revision,
                    folders,
                    lambda text: progression(text, advance["fait"], advance["total"]),
                    annule=cancelled,
                    progres=lambda fait, total: advance.update(fait=fait, total=total),
                    port=self.exllamav3_port(),
                    contexte=self._context_length(),
                )
                progression(_t("Modèle téléchargé : {}.").format(repository), 1, 1)
            else:
                raise EngineError(_t("Action impossible avec ce serveur."))
        except EngineError:
            raise
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            raise EngineError(str(error)) from error

    def _actions_lmstudio(self):
        installed = self._lmstudio() is not None
        offline_mode = engines.CONTEXT["hors_ligne"]()
        active = OpenAIEngine.is_active(self)
        missing_text = _t("LM Studio n'est pas installé.")
        network_text = _t("Mode hors ligne : aucun téléchargement.") if offline_mode else ""
        return {
            "installer": {
                "possible": not installed and not offline_mode,
                "raison": network_text
                or (
                    _t("Déjà installé.")
                    if installed
                    else _t(
                        "Télécharge l'installeur officiel de LM Studio (lmstudio.ai) et le lance ; il vérifie lui-même ce qu'il télécharge."
                    )
                ),
            },
            "mettre_a_jour": {
                "possible": installed and not offline_mode,
                "raison": network_text
                or (_t("Met à jour LM Studio (lms daemon update).") if installed else missing_text),
            },
            "desinstaller": {
                "possible": False,
                "raison": _t(
                    "Lutin ne désinstalle pas LM Studio : ses modèles sont dans son dossier (~/.lmstudio). Supprime-le toi-même si tu le veux vraiment."
                ),
            },
            "reinstaller": {
                "possible": installed and not offline_mode,
                "raison": network_text
                or (_t("Relance l'installeur officiel de LM Studio.") if installed else missing_text),
            },
            "demarrer": {
                "possible": installed and not active,
                "raison": _t("Il tourne déjà.")
                if active
                else (
                    _t("Démarre le démon et le serveur de LM Studio sur cette machine seulement (127.0.0.1).")
                    if installed
                    else missing_text
                ),
            },
            "arreter": {
                "possible": active,
                "raison": _t("Arrête le serveur et le démon de LM Studio et libère la mémoire.")
                if active
                else _t("Il n'est pas démarré."),
            },
        }

    def _run_lmstudio(self, action, progression):
        from .. import lmstudio

        def cancelled():
            return bool(engines.TASKS.get(self.id, {}).get("annule"))

        try:
            if action in ("installer", "mettre_a_jour", "reinstaller"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                if action == "mettre_a_jour" and self._lmstudio():
                    progression(_t("Mise à jour de LM Studio…"), 0, 0)
                    lmstudio.update()
                else:
                    lmstudio.install(lambda text: progression(text, 0, 0), annule=cancelled)
                self._start_after_install(
                    progression, 2, "LM Studio", lambda: lmstudio.start(self.lmstudio_port()), _t("quelques secondes")
                )
            elif action == "demarrer":
                progression(_t("Démarrage de LM Studio…"), 0, 0)
                lmstudio.start(self.lmstudio_port())
            elif action == "arreter":
                if not lmstudio.stop():
                    raise EngineError(_t("LM Studio n'a pas confirmé son arrêt."))
            elif action.startswith("telecharger:"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                name = action.split(":", 1)[1]
                progression(_t("Téléchargement de {}…").format(name), 0, 0)
                lmstudio.download(name, lambda text: progression(text, 0, 0), annule=cancelled)
                progression(_t("Modèle téléchargé : {}.").format(name), 1, 1)
            else:
                raise EngineError(_t("Action impossible avec ce serveur."))
        except EngineError:
            raise
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            raise EngineError(str(error)) from error
