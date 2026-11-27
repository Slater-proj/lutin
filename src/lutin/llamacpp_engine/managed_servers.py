"""The actions of the managed servers ExLlamaV3 and LM Studio (install, update, start, stop, uninstall) and how
`ExternalEngine` carries them out (ADR 0020)."""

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

        e = self._exl() is not None
        hl = engines.CONTEXT["hors_ligne"]()
        actif = OpenAIEngine.actif(self)
        sans = _t("ExLlamaV3 n'est pas installé.")
        reseau = _t("Mode hors ligne : aucun téléchargement.") if hl else ""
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
                fabricants = {g.fabricant for g in (getattr(engines.CONTEXT["profil"](), "gpus", None) or [])}
            except Exception:  # noqa: BLE001  (profil illisible : on laisse essayer)
                fabricants = {"nvidia"}
            if "nvidia" not in fabricants:
                obstacle = _t("Il faut une carte graphique NVIDIA : aucune n'a été détectée.")
        peut_installer = not e and not hl and not obstacle
        return {
            "installer": {
                "possible": peut_installer,
                "raison": obstacle
                or reseau
                or (
                    _t("Déjà installé.")
                    if e
                    else _t(
                        "Télécharge TabbyAPI (GitHub) et installe ses dépendances dans un environnement Python dédié : plusieurs Go (torch), compte quelques minutes."
                    )
                ),
            },
            "mettre_a_jour": {
                "possible": e and not hl,
                "raison": reseau
                or (
                    _t("Récupère le dernier code de TabbyAPI et met à jour ExLlamaV3 ; tes modèles sont gardés.")
                    if e
                    else sans
                ),
            },
            "desinstaller": {
                "possible": e,
                "raison": _t(
                    "Arrête TabbyAPI et supprime le programme et son environnement ; tes modèles téléchargés restent où ils sont."
                )
                if e
                else sans,
            },
            "reinstaller": {
                "possible": e and not hl,
                "raison": reseau or (_t("Refait l'installation de TabbyAPI et de ses dépendances.") if e else sans),
            },
            "demarrer": {
                "possible": e and not actif,
                "raison": _t("Il tourne déjà.")
                if actif
                else (
                    _t(
                        "Lance TabbyAPI sur cette machine seulement (127.0.0.1) ; le premier démarrage peut durer quelques minutes."
                    )
                    if e
                    else sans
                ),
            },
            "arreter": {
                "possible": actif,
                "raison": _t("Arrête TabbyAPI et libère la mémoire de la carte graphique.")
                if actif
                else _t("Il n'est pas démarré."),
            },
        }

    def _faire_exllamav3(self, action, progression):
        from .. import exllamav3

        annule = lambda: bool(engines.TASKS.get(self.id, {}).get("annule"))  # noqa: E731
        dossiers = self._dossiers()
        try:
            if action in ("installer", "mettre_a_jour", "reinstaller"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                if self.exllamav3_choisi() and OpenAIEngine.actif(self):
                    exllamav3.stop(dossiers)  # on ne remplace pas un programme qui tourne
                avancement = {
                    "fait": 0,
                    "total": exllamav3.INSTALL_STEPS + 1,
                }  # les étapes de l'installation, puis le démarrage : une barre qui avance de vrai
                progression(_t("Installation d'ExLlamaV3 (TabbyAPI)…"), 0, avancement["total"])
                r = exllamav3.install(
                    dossiers,
                    self.port_exllamav3(),
                    lambda texte: progression(texte, avancement["fait"], avancement["total"]),
                    annule=annule,
                    etape=lambda n, total: avancement.update(fait=n - 1),
                    contexte=self._contexte(),
                )
                self._demarrer_apres_installation(
                    progression,
                    avancement["total"],
                    "ExLlamaV3 " + (r["lib"] or r["tabby"][:7]),
                    lambda: exllamav3.start(self.port_exllamav3(), dossiers, contexte=self._contexte()),
                    _t("le premier démarrage charge torch : une à deux minutes"),
                )
            elif action == "desinstaller":
                exllamav3.uninstall(dossiers)
            elif action == "demarrer":
                progression(_t("Démarrage d'ExLlamaV3 (le premier démarrage peut être long)…"), 0, 0)
                exllamav3.start(self.port_exllamav3(), dossiers, contexte=self._contexte())
            elif action == "arreter":
                exllamav3.stop(dossiers)
            elif action.startswith("telecharger:"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                depot, _, revision = action.split(":", 1)[1].partition("@")
                avance = {"fait": 0, "total": 0}
                progression(_t("Téléchargement de {}…").format(depot), 0, 0)
                exllamav3.download_model(
                    depot,
                    revision,
                    dossiers,
                    lambda texte: progression(texte, avance["fait"], avance["total"]),
                    annule=annule,
                    progres=lambda fait, total: avance.update(fait=fait, total=total),
                    port=self.port_exllamav3(),
                    contexte=self._contexte(),
                )
                progression(_t("Modèle téléchargé : {}.").format(depot), 1, 1)
            else:
                raise EngineError(_t("Action impossible avec ce serveur."))
        except EngineError:
            raise
        except (ValueError, OSError, subprocess.SubprocessError) as e:
            raise EngineError(str(e))

    def _actions_lmstudio(self):
        lms = self._lms() is not None
        hl = engines.CONTEXT["hors_ligne"]()
        actif = OpenAIEngine.actif(self)
        sans = _t("LM Studio n'est pas installé.")
        reseau = _t("Mode hors ligne : aucun téléchargement.") if hl else ""
        return {
            "installer": {
                "possible": not lms and not hl,
                "raison": reseau
                or (
                    _t("Déjà installé.")
                    if lms
                    else _t(
                        "Télécharge l'installeur officiel de LM Studio (lmstudio.ai) et le lance ; il vérifie lui-même ce qu'il télécharge."
                    )
                ),
            },
            "mettre_a_jour": {
                "possible": lms and not hl,
                "raison": reseau or (_t("Met à jour LM Studio (lms daemon update).") if lms else sans),
            },
            "desinstaller": {
                "possible": False,
                "raison": _t(
                    "Lutin ne désinstalle pas LM Studio : ses modèles sont dans son dossier (~/.lmstudio). Supprime-le toi-même si tu le veux vraiment."
                ),
            },
            "reinstaller": {
                "possible": lms and not hl,
                "raison": reseau or (_t("Relance l'installeur officiel de LM Studio.") if lms else sans),
            },
            "demarrer": {
                "possible": lms and not actif,
                "raison": _t("Il tourne déjà.")
                if actif
                else (
                    _t("Démarre le démon et le serveur de LM Studio sur cette machine seulement (127.0.0.1).")
                    if lms
                    else sans
                ),
            },
            "arreter": {
                "possible": actif,
                "raison": _t("Arrête le serveur et le démon de LM Studio et libère la mémoire.")
                if actif
                else _t("Il n'est pas démarré."),
            },
        }

    def _faire_lmstudio(self, action, progression):
        from .. import lmstudio

        annule = lambda: bool(engines.TASKS.get(self.id, {}).get("annule"))  # noqa: E731
        try:
            if action in ("installer", "mettre_a_jour", "reinstaller"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                if action == "mettre_a_jour" and self._lms():
                    progression(_t("Mise à jour de LM Studio…"), 0, 0)
                    lmstudio.update()
                else:
                    lmstudio.install(lambda texte: progression(texte, 0, 0), annule=annule)
                self._demarrer_apres_installation(
                    progression, 2, "LM Studio", lambda: lmstudio.start(self.port_lmstudio()), _t("quelques secondes")
                )
            elif action == "demarrer":
                progression(_t("Démarrage de LM Studio…"), 0, 0)
                lmstudio.start(self.port_lmstudio())
            elif action == "arreter":
                if not lmstudio.stop():
                    raise EngineError(_t("LM Studio n'a pas confirmé son arrêt."))
            elif action.startswith("telecharger:"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                nom = action.split(":", 1)[1]
                progression(_t("Téléchargement de {}…").format(nom), 0, 0)
                lmstudio.download(nom, lambda texte: progression(texte, 0, 0), annule=annule)
                progression(_t("Modèle téléchargé : {}.").format(nom), 1, 1)
            else:
                raise EngineError(_t("Action impossible avec ce serveur."))
        except EngineError:
            raise
        except (ValueError, OSError, subprocess.SubprocessError) as e:
            raise EngineError(str(e))
