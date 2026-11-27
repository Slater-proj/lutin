"""`ExternalEngine`: any other OpenAI-compatible server, reached by its address, and its subclasses, the servers Lutin
installs and starts itself (ExLlamaV3, LM Studio, Colibri; ADR 0020)."""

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
    """Un autre serveur compatible OpenAI (vLLM, Strata, ik_llama.cpp, un llama-server distant…) : une adresse et, si besoin, une clé. Lutin n'installe rien, il s'y connecte.
    Ses sous-classes (`MoteurServeurGere`) sont les serveurs que Lutin installe et lance lui-même : leur `serveur` est fixe (ADR 0020)."""

    id = engines.OPENAI
    nom = "Autre serveur (compatible OpenAI)"
    adresse_modifiable = True
    serveur = ""  # "" : un serveur joint par son adresse seule ; sinon l'un de engines.MANAGED_SERVERS

    @property
    def description(self):
        if self.exllamav3_choisi():
            return _t(
                "ExLlamaV3, installé et lancé par Lutin à travers TabbyAPI (son serveur officiel), sur cette machine, avec une carte NVIDIA. Les modèles (format EXL3) se téléchargent depuis l'onglet Modèles."
            )
        if self.lmstudio_choisi():
            return _t(
                "LM Studio, installé et lancé par Lutin sans son interface (son démon « llmster »), sur cette machine. Les modèles se téléchargent depuis l'onglet Modèles."
            )
        if self.colibri_choisi():
            return _t(
                "Colibri, installé et lancé par Lutin sur cette machine (expérimental). Son modèle se télécharge depuis l'onglet Modèles."
            )
        return _t(
            "Tout serveur qui parle l'interface OpenAI : vLLM, Strata, ik_llama.cpp, un llama-server sur un autre ordinateur… Tu donnes son adresse ; il gère ses modèles lui-même. ExLlamaV3, LM Studio et Colibri, que Lutin sait installer, ont chacun leur carte."
        )

    @property
    def points_forts(self):
        if self.exllamav3_choisi():
            return (
                _t(
                    "Très rapide sur une carte NVIDIA, avec des modèles très compressés (EXL3) qui gardent leur qualité."
                ),
                _t(
                    "Installation, démarrage, arrêt, mise à jour et téléchargement de modèles depuis Lutin ; il n'écoute que sur cette machine (127.0.0.1)."
                ),
            )
        if self.lmstudio_choisi():
            return (
                _t(
                    "Installation, démarrage, arrêt, mise à jour et téléchargement de modèles depuis Lutin, avec l'installeur officiel de LM Studio."
                ),
                _t("Il n'écoute que sur cette machine (127.0.0.1)."),
            )
        if self.colibri_choisi():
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
    def points_faibles(self):
        if self.exllamav3_choisi():
            return (
                _t(
                    "Carte NVIDIA obligatoire ; l'installation télécharge plusieurs Go (torch) dans un environnement Python dédié."
                ),
                _t(
                    "Lutin n'a pas essayé cette intégration sur une vraie carte NVIDIA ; TabbyAPI est un projet communautaire en évolution rapide."
                ),
            )
        if self.lmstudio_choisi():
            return (
                _t(
                    "Lutin lance l'installeur officiel de LM Studio (lmstudio.ai) sans l'avoir testé sur une vraie installation."
                ),
                _t("Lutin ne le désinstalle pas : ses modèles sont dans son dossier (~/.lmstudio)."),
            )
        if self.colibri_choisi():
            return (
                _t("Moteur jeune : le démarrage avec un vrai modèle n'a pas été vérifié avec Lutin."),
                _t("Il demande un modèle préparé par Colibri (plusieurs dizaines de Go) : Lutin ne le télécharge pas."),
            )
        return (
            _t("Lutin ne peut ni installer, ni démarrer, ni mettre à jour ce serveur, ni lui télécharger de modèle."),
            _t("Selon le serveur, les appels d'outils ou les images peuvent ne pas fonctionner."),
        )

    def config(self):
        return section(read_config(), self.id)

    # -- Colibri : installé et lancé par Lutin (sur cette machine, 127.0.0.1)
    def colibri_choisi(self):
        return self.serveur == engines.COLIBRI

    def port_colibri(self):
        from .. import colibri

        try:
            p = int(self.config().get("port_colibri") or 0)
        except (TypeError, ValueError):
            p = 0
        return p if 1024 <= p <= 65535 else colibri.DEFAULT_PORT

    # -- LM Studio : installé et lancé par Lutin sans son interface (démon llmster + commande lms), sur cette machine seulement
    def lmstudio_choisi(self):
        return self.serveur == engines.LMSTUDIO

    def port_lmstudio(self):
        from .. import lmstudio

        try:
            p = int(self.config().get("port_lmstudio") or 0)
        except (TypeError, ValueError):
            p = 0
        return p if 1024 <= p <= 65535 else lmstudio.DEFAULT_PORT

    # -- ExLlamaV3 : installé et lancé par Lutin à travers TabbyAPI (environnement Python dédié), sur cette machine seulement, carte NVIDIA
    def exllamav3_choisi(self):
        return self.serveur == engines.EXLLAMAV3

    def charge_connue(self):
        return (
            self.exllamav3_choisi()
        )  # TabbyAPI dit quel modèle il a chargé (GET /v1/model) ; les autres serveurs de cette carte ne le disent pas

    def en_memoire(self, modele):
        """ExLlamaV3 charge le modèle à la première demande : tant qu'aucune n'est faite, ou que le serveur est arrêté, rien n'est en mémoire."""
        if not self.exllamav3_choisi():
            return super().en_memoire(modele)
        try:
            charge = self._json("/model", None, 3)
        except (urllib.error.URLError, OSError, ValueError):
            return None  # arrêté, ou « aucun modèle chargé » (TabbyAPI répond alors par une erreur)
        return {"taille": 0, "vram": 0} if str(charge.get("id") or "") == str(modele) else None

    def cache_reserve(self, modele, ctx):
        """TabbyAPI réserve `cache_size` en Q8 dès le chargement, sur la carte seule : sans ce compte, le garde-fou laissait charger un 27B de 16,5 Go dans 18 Go libres,
        et TabbyAPI répondait « Insufficient VRAM in split for model and cache »."""
        if not self.exllamav3_choisi() or not modele or not ctx or Path(str(modele)).name != str(modele):
            return 0
        from .. import exllamav3, kv_cache, model_fit

        kv = (
            kv_cache.of_folder(exllamav3.folder_models(self._dossiers()) / str(modele))
            or model_fit.DEFAULT_KV_MB_PER_1K
        )
        return int(kv * (int(ctx) / 1000) / 1024 * 0.5 * 1024**3)

    def port_exllamav3(self):
        from .. import exllamav3

        try:
            p = int(self.config().get("port_exllamav3") or 0)
        except (TypeError, ValueError):
            p = 0
        return p if 1024 <= p <= 65535 else exllamav3.DEFAULT_PORT

    def _exl(self):
        """{tabby, lib} si ExLlamaV3 est installé par Lutin, sinon None."""
        from .. import exllamav3

        return exllamav3.installed(self._dossiers()) if engines.CONTEXT["donnees"]() else None

    def _demarrer_apres_installation(self, progression, total, nom, demarrer, patience):
        """Un serveur qu'on vient d'installer est démarré tout de suite : on ne laisse pas l'utilisateur devant un bouton « Démarrer » qu'il devrait deviner. Un échec ne défait pas l'installation : il est dit."""
        progression(_t("Étape {}/{} : démarrage de {} ({})…").format(total, total, nom, patience), total - 1, total)
        try:
            demarrer()
        except (ValueError, OSError, subprocess.SubprocessError) as e:
            progression(
                "⚠ "
                + _t("{} est installé, mais il ne démarre pas : {} — clique sur « Démarrer » pour réessayer.").format(
                    nom, str(e).splitlines()[0][:160]
                ),
                total,
                total,
            )
            return
        progression(_t("Installé et démarré : {}.").format(nom), total, total)

    def _contexte(self):
        """La longueur de conversation des réglages de Lutin (en jetons) : TabbyAPI ne réserve en mémoire vidéo que celle-là, pas la longueur maximale du modèle."""
        try:
            from .. import core as _m

            return int(_m.settings().get("num_ctx") or 0)
        except Exception:  # noqa: BLE001  (réglages illisibles : la valeur prudente d'exllamav3.py)
            return 0

    def _lms(self):
        """Le chemin de la commande `lms` si LM Studio (ou son démon) est installé, sinon None."""
        from .. import lmstudio

        return lmstudio.lms_path()

    def modele_colibri(self):
        from .. import colibri

        return (
            str(self.config().get("modele_colibri") or "") or colibri.model_of_setup()
        )  # sinon celui que « coli setup » a préparé

    def _dossiers(self):
        d = {"donnees": engines.CONTEXT["donnees"]()}
        choisi = self.config().get("dossier_modeles") if self.exllamav3_choisi() else None
        if choisi:
            d["modeles"] = choisi
        return d

    def info_dossier(self):
        """Les mêmes lignes que pour Ollama et llama.cpp : où le serveur géré par Lutin est installé et où sont ses modèles ({} quand le serveur choisi n'est pas géré par Lutin).
        Le dossier d'installation se choisit une fois pour tous les moteurs (« Dossier des moteurs ») ; celui des modèles, moteur par moteur quand c'est possible."""
        libre = free_space
        dossiers = self._dossiers()
        if self.exllamav3_choisi():
            from .. import exllamav3

            actuel, modeles = exllamav3.folder(dossiers), exllamav3.folder_models(dossiers)
            return {
                "actuel": str(actuel),
                "propose": "",
                "defaut": str(actuel),
                "personnalise": False,
                "libre_go": {"actuel": libre(actuel), "propose": None, "defaut": libre(actuel)},
                "installe": self._exl() is not None,
                "modifiable": False,
                "par": "moteurs",
                "modeles": {
                    "actuel": str(modeles),
                    "libre_go": libre(modeles),
                    "modifiable": True,
                    "personnalise": bool(self.config().get("dossier_modeles")),
                },
            }
        if self.colibri_choisi():
            from .. import colibri

            actuel, modeles = colibri.folder_colibri(dossiers), colibri.folder_models(dossiers)
            return {
                "actuel": str(actuel),
                "propose": "",
                "defaut": str(actuel),
                "personnalise": False,
                "libre_go": {"actuel": libre(actuel), "propose": None, "defaut": libre(actuel)},
                "installe": self._colibri() is not None,
                "modifiable": False,
                "par": "moteurs",
                "modeles": {
                    "actuel": str(modeles),
                    "libre_go": libre(modeles),
                    "modifiable": False,
                    "personnalise": False,
                },
            }
        if self.lmstudio_choisi():
            actuel = Path.home() / ".lmstudio"
            return {
                "actuel": str(actuel),
                "propose": "",
                "defaut": str(actuel),
                "personnalise": False,
                "libre_go": {"actuel": libre(actuel), "propose": None, "defaut": libre(actuel)},
                "installe": self._lms() is not None,
                "modifiable": False,
                "par": "programme",
                "modeles": {
                    "actuel": str(actuel / "models"),
                    "libre_go": libre(actuel / "models"),
                    "modifiable": False,
                    "personnalise": False,
                },
            }
        return {}

    def arreter_gere(self):
        """Arrête le serveur géré par Lutin qui est choisi en ce moment (Colibri, LM Studio ou ExLlamaV3), s'il tourne. Vrai si quelque chose a été arrêté."""
        if not (self.colibri_choisi() or self.lmstudio_choisi() or self.exllamav3_choisi()) or not OpenAIEngine.actif(
            self
        ):
            return False
        if self.exllamav3_choisi():
            from .. import exllamav3

            exllamav3.stop(self._dossiers())
        elif self.lmstudio_choisi():
            from .. import lmstudio

            if not lmstudio.stop():
                raise EngineError(_t("LM Studio n'a pas confirmé son arrêt."))
        else:
            self._arreter_colibri()
        return True

    def _colibri(self):
        """(version, dossier de coli) si Colibri est installé par Lutin, sinon None."""
        from .. import colibri

        return colibri.installed(self._dossiers()) if engines.CONTEXT["donnees"]() else None

    def version(self):
        if self.exllamav3_choisi():
            e = self._exl()
            return (e["lib"] or e["tabby"][:7]) if e else ""
        t = self._colibri() if self.colibri_choisi() else None
        return t[0] if t else ""

    def adresse(self):
        if self.exllamav3_choisi():
            return f"http://127.0.0.1:{self.port_exllamav3()}/v1"
        if self.lmstudio_choisi():
            return f"http://127.0.0.1:{self.port_lmstudio()}/v1"
        if self.colibri_choisi():
            return f"http://127.0.0.1:{self.port_colibri()}/v1"
        return self.config().get("url", "")

    def cle(self):
        return self.config().get("cle", "")

    def statut(self):
        if self.exllamav3_choisi():
            e = self._exl()
            actif = OpenAIEngine.actif(self)
            if actif:
                detail = _t("ExLlamaV3 répond sur {}").format(self.adresse())
            elif e:
                detail = _t("ExLlamaV3 est installé mais son serveur est arrêté : démarre-le.")
            else:
                detail = _t("ExLlamaV3 n'est pas installé.")
            return {
                "installe": bool(e) or actif,
                "actif": actif,
                "version": self.version(),
                "detail": detail,
                "mode": "gere",
                "installe_par_lutin": bool(e),
            }
        if self.lmstudio_choisi():
            lms = self._lms()
            actif = OpenAIEngine.actif(self)
            if actif:
                detail = _t("LM Studio répond sur {}").format(self.adresse())
            elif lms:
                detail = _t("LM Studio est installé mais son serveur est arrêté : démarre-le.")
            else:
                detail = _t("LM Studio n'est pas installé.")
            return {
                "installe": bool(lms) or actif,
                "actif": actif,
                "version": "",
                "detail": detail,
                "mode": "gere",
                "installe_par_lutin": bool(lms),
            }
        if self.colibri_choisi():
            trouve = self._colibri()
            actif = OpenAIEngine.actif(self)
            if actif:
                detail = _t("Colibri répond sur {}").format(self.adresse())
            elif trouve:
                detail = _t("Colibri est installé mais arrêté : indique le dossier de son modèle puis démarre-le.")
            else:
                detail = _t("Colibri n'est pas installé.")
            return {
                "installe": bool(trouve) or actif,
                "actif": actif,
                "version": trouve[0] if trouve else "",
                "detail": detail,
                "mode": "gere",
                "installe_par_lutin": bool(trouve),
            }
        if not self.adresse():
            return {
                "installe": True,
                "actif": False,
                "version": "",
                "detail": _t("Aucune adresse : indique celle du serveur ci-dessous."),
                "mode": "externe",
            }
        actif = OpenAIEngine.actif(self)
        return {
            "installe": True,
            "actif": actif,
            "version": "",
            "detail": _t("Connecté à {}").format(self.adresse())
            if actif
            else _t("Le serveur {} ne répond pas.").format(self.adresse()),
            "mode": "externe",
        }

    def actions(self):
        if self.exllamav3_choisi():
            return self._actions_exllamav3()
        if self.lmstudio_choisi():
            return self._actions_lmstudio()
        if not self.colibri_choisi():
            raison = _t(
                "Sans objet : Lutin ne gère pas ce serveur. ExLlamaV3, LM Studio et Colibri, qu'il sait installer, ont chacun leur carte."
            )
            return {a: {"possible": False, "raison": raison} for a in engines.ACTIONS}
        trouve = self._colibri() is not None
        hl = engines.CONTEXT["hors_ligne"]()
        actif = OpenAIEngine.actif(self)
        modele = self.modele_colibri()
        modele_ok = bool(modele) and Path(modele).is_dir()
        sans = _t("Colibri n'est pas installé.")
        reseau = _t("Mode hors ligne : aucun téléchargement.") if hl else ""
        if not trouve:
            demarrer = sans
        elif actif:
            demarrer = _t("Il tourne déjà.")
        elif not modele:
            demarrer = _t("Prépare d'abord un modèle : onglet Modèles, carte Colibri.")
        elif not modele_ok:
            demarrer = _t("Le dossier du modèle n'existe pas : {}").format(modele)
        else:
            demarrer = _t("Lance Colibri sur cette machine seulement (127.0.0.1), avec le modèle réglé ci-dessous.")
        return {
            "installer": {
                "possible": not trouve and not hl,
                "raison": reseau
                or (
                    _t("Déjà installé.")
                    if trouve
                    else _t("Télécharge l'archive officielle de Colibri et vérifie sa somme SHA-256.")
                ),
            },
            "mettre_a_jour": {
                "possible": trouve and not hl,
                "raison": reseau
                or (
                    _t("Installe la dernière version de Colibri ; ton dossier de modèle est gardé.") if trouve else sans
                ),
            },
            "desinstaller": {
                "possible": trouve,
                "raison": _t("Arrête et supprime le programme Colibri (ton modèle reste où il est).")
                if trouve
                else sans,
            },
            "reinstaller": {
                "possible": trouve and not hl,
                "raison": reseau or (_t("Télécharge de nouveau la dernière version de Colibri.") if trouve else sans),
            },
            "demarrer": {"possible": trouve and not actif and modele_ok, "raison": demarrer},
            "arreter": {
                "possible": actif,
                "raison": _t("Arrête Colibri et libère la mémoire.") if actif else _t("Il n'est pas démarré."),
            },
        }

    def faire(self, action, progression):
        if self.exllamav3_choisi():
            return self._faire_exllamav3(action, progression)
        if self.lmstudio_choisi():
            return self._faire_lmstudio(action, progression)
        if not self.colibri_choisi():
            raise EngineError(_t("Action impossible : Lutin ne gère pas ce serveur."))
        from .. import colibri

        dossiers = self._dossiers()
        try:
            if action in ("installer", "mettre_a_jour", "reinstaller"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                progression(_t("Recherche de la dernière version de Colibri…"), 0, 0)
                actuelle = self._colibri()
                if action == "reinstaller" and actuelle:
                    shutil.rmtree(colibri.folder_colibri(dossiers) / ("v" + actuelle[0]), ignore_errors=True)
                version, _ = colibri.install(dossiers=dossiers, dire=lambda texte: progression(texte, 0, 0))
                progression(_t("Installé : Colibri {}.").format(version), 1, 1)
            elif action == "desinstaller":
                if OpenAIEngine.actif(self):
                    self._arreter_colibri()
                shutil.rmtree(colibri.folder_colibri(dossiers), ignore_errors=True)
            elif action.startswith("preparer:"):
                if engines.CONTEXT["hors_ligne"]():
                    raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
                progression(_t("Colibri prépare le modèle…"), 0, 0)
                colibri.prepare(
                    action.split(":", 1)[1],
                    self.port_colibri(),
                    dossiers,
                    lambda texte: progression(texte, 0, 0),
                    annule=lambda: bool(engines.TASKS.get(self.id, {}).get("annule")),
                )
                progression(_t("Modèle prêt : Colibri répond sur le port {}.").format(self.port_colibri()), 1, 1)
            elif action == "demarrer":
                progression(_t("Démarrage de Colibri (le chargement du modèle peut être long)…"), 0, 0)
                colibri.start(self.modele_colibri(), self.port_colibri(), dossiers=dossiers)
            elif action == "arreter":
                self._arreter_colibri()
            else:
                raise EngineError(_t("Action impossible avec ce serveur."))
        except EngineError:
            raise
        except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError, zipfile.BadZipFile) as e:
            raise EngineError(str(e))

    def supprimer_modele(self, nom):
        """Supprime un modèle téléchargé par un serveur que Lutin gère (ExLlamaV3, LM Studio, Colibri). Un serveur qui tourne peut tenir le fichier : il est refusé avec la marche à suivre."""
        if not (self.exllamav3_choisi() or self.lmstudio_choisi() or self.colibri_choisi()):
            raise EngineError(_t("Ce serveur gère ses modèles lui-même."))
        nom_serveur = "ExLlamaV3" if self.exllamav3_choisi() else ("LM Studio" if self.lmstudio_choisi() else "Colibri")
        try:
            if self.exllamav3_choisi():
                from .. import exllamav3

                for essai in range(6):
                    try:
                        exllamav3.remove_model(nom, self._dossiers())
                        break
                    except PermissionError:  # le serveur tient le modèle ouvert : on l'arrête (l'utilisateur a confirmé la suppression) et on réessaie quelques secondes ; rien n'est touché tant que ça échoue
                        if essai == 0 and OpenAIEngine.actif(self):
                            exllamav3.stop(self._dossiers())
                        if essai == 5:
                            raise
                        time.sleep(1)
            elif self.lmstudio_choisi():
                from .. import lmstudio

                lmstudio.remove_model(nom)
            else:
                from .. import colibri

                if OpenAIEngine.actif(self):
                    self._arreter_colibri()  # Colibri lit son modèle depuis le disque : arrêté avant d'être effacé
                colibri.remove_model(nom, self._dossiers())
        except PermissionError:
            raise EngineError(
                _t("Le modèle est utilisé : arrête {} (bouton « Arrêter »), puis supprime-le.").format(nom_serveur)
            )
        except (ValueError, OSError) as e:
            raise EngineError(str(e))

    def _arreter_colibri(self):
        from .. import colibri

        if not colibri.stop(self.port_colibri(), dossiers=self._dossiers()):
            raise EngineError(_t("Colibri n'a pas confirmé son arrêt : regarde son journal."))

    def telechargeable(self):
        return {"possible": False, "raison": _t("Un serveur externe gère ses modèles lui-même."), "genre": "aucun"}

    def grille(self):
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
            if self.exllamav3_choisi()
            else (
                ("adapte", _t("Depuis Hugging Face (modèles GGUF), par Lutin."))
                if self.lmstudio_choisi()
                else (
                    ("adapte", _t("Colibri prépare et télécharge ses modèles."))
                    if self.colibri_choisi()
                    else ("non", _t("Le serveur gère ses modèles lui-même."))
                )
            ),
            "installation": (
                "non_teste",
                _t("Lutin installe et lance Colibri ; le démarrage avec un vrai modèle n'est pas vérifié."),
            )
            if self.colibri_choisi()
            else (
                (
                    "non_teste",
                    _t("Lutin installe et lance ExLlamaV3 (TabbyAPI) ; pas essayé sur une vraie carte NVIDIA."),
                )
                if self.exllamav3_choisi()
                else (
                    (
                        "non_teste",
                        _t("Lutin lance l'installeur officiel de LM Studio ; pas essayé sur une vraie installation."),
                    )
                    if self.lmstudio_choisi()
                    else ("non", _t("Lutin n'installe pas ce serveur."))
                )
            ),
        }


class ManagedServerEngine(ExternalEngine):
    """Un serveur compatible OpenAI que Lutin installe, démarre et nourrit de modèles lui-même, sur cette machine seulement (127.0.0.1) : un moteur à part entière,
    avec sa carte (ADR 0020). Son adresse ne se règle pas : elle vient de son port."""

    adresse_modifiable = False


class ExLlamaV3Engine(ManagedServerEngine):
    id = serveur = engines.EXLLAMAV3
    nom = "ExLlamaV3"

    def compatibilite(self):
        possible, raison = super().compatibilite()
        from .. import exllamav3

        if possible and not exllamav3.python_compatible():
            return False, _t("Python {}.{} n'est pas pris en charge par TabbyAPI (3.10 à 3.14).").format(
                *sys.version_info[:2]
            )
        return possible, raison


class LMStudioEngine(ManagedServerEngine):
    id = serveur = engines.LMSTUDIO
    nom = "LM Studio"


class ColibriEngine(ManagedServerEngine):
    id = serveur = engines.COLIBRI
    nom = "Colibri"
