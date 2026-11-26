"""The Ollama engine: its HTTP API (JSON requests, streamed answers, keep-alive), the capabilities it announces, its state and
the path of its program."""

from pathlib import Path
from .. import llamacpp_engine as _llamacpp
from .. import engines as _moteurs
from .. import engine_capabilities as _aptitudes
from .. import ollama_client
from .. import offline as _hl
from ..i18n import t as _t
import json
import os
import shutil
import sys
import tempfile
import urllib.request
from .. import core as _m
from .. import agent  # names that tests replace on lutin.agent are read through it at call time


CAPABILITIES = {}  # modèle -> capacités annoncées par Ollama (« tools », « thinking »...), gardées en mémoire


def ollama_capabilities(modele):
    """Ce que le modèle sait faire d'après Ollama (/api/show). None si Ollama ne le dit pas (ancienne version) ou ne répond pas."""
    if modele in CAPABILITIES:
        return CAPABILITIES[modele]
    try:
        caps = agent.ollama_json("/api/show", {"model": modele}, 5).get("capabilities")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if isinstance(caps, list):
        CAPABILITIES[modele] = set(caps)
        return CAPABILITIES[modele]
    return None


def keep_alive_duration():
    """Combien de temps Ollama garde le modèle en mémoire après une réponse. Avec « Décharger le modèle quand ComfyUI génère », on peut le garder longtemps (pas de rechargement
    de 30 s à 2 min entre deux questions) : la surveillance le décharge d'elle-même dès que ComfyUI a besoin de la carte. Sinon, le réglage d'Ollama (5 minutes)."""
    r = _m.settings()
    if r.get("garde_min") is not None:
        return "{}m".format(r["garde_min"])  # réglé à la main : 0 = déchargé dès la fin de la réponse
    return "30m" if r.get("liberer_si_comfy", True) else None


def with_keep_alive(corps):
    """Ajoute la durée de garde du modèle à une requête /api/chat (sinon Ollama remet son délai par défaut de 5 minutes à chaque requête)."""
    ka = keep_alive_duration() if isinstance(corps, dict) and "keep_alive" not in corps else None
    return dict(corps, keep_alive=ka) if ka else corps


def ollama_json(chemin, corps=None, delai=8):
    if chemin in ("/api/chat", "/api/generate"):
        corps = with_keep_alive(corps)
    else:
        from .. import local_ports

        local_ports.check(
            _m.OLLAMA
        )  # une lecture (liste, état) : un Ollama local arrêté se sait en 0,25 s, pas en 2 s sous Windows
    donnees = None if corps is None else json.dumps(corps).encode("utf-8")
    req = urllib.request.Request(_m.OLLAMA + chemin, data=donnees, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=delai) as r:
        return json.loads(r.read().decode("utf-8"))


def ps_ollama(nom):
    """Le modèle est-il en mémoire, et quelle part est sur la carte graphique ? (None = pas chargé ou Ollama muet)"""
    try:
        for m in agent.ollama_json("/api/ps", None, 3).get("models", []):
            if m.get("name") == nom or m.get("model") == nom:
                return {"taille": m.get("size") or 0, "vram": m.get("size_vram") or 0}
    except (urllib.error.URLError, OSError, ValueError):
        pass
    return None


class _OllamaStream:
    """Les évènements d'une réponse en flux d'Ollama (une ligne JSON par évènement). Fermer le gestionnaire ferme la connexion : Ollama arrête de générer."""

    def __init__(self, reponse):
        self.reponse = reponse

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.reponse.close()
        return False

    def __iter__(self):
        for brut in self.reponse:
            try:
                yield json.loads(brut.decode("utf-8"))
            except ValueError:
                continue


class OllamaEngine(_moteurs.Engine):
    """Ollama : le moteur d'origine de Lutin. Il enveloppe les fonctions de ce module (ollama_json, etat_ollama, capacites, ps_modele) : rien de ce qui marchait ne change."""

    id = _moteurs.OLLAMA
    nom = "Ollama"
    genre = "ollama"
    gere_modeles = True

    @property
    def description(self):
        return _t(
            "Le moteur installé et géré par Lutin : modèles téléchargés depuis la bibliothèque d'Ollama, réglages de vitesse et de mémoire."
        )

    @property
    def points_forts(self):
        return (
            _t(
                "Le plus simple : un clic pour télécharger un modèle de sa bibliothèque, qui garde plusieurs modèles prêts."
            ),
            _t("Décharge tout seul un modèle inutilisé et en recharge un autre à la demande."),
            _t("Lutin sait le régler (cœurs, mémoire, contexte) et en mesurer la vitesse."),
        )

    @property
    def points_faibles(self):
        return (
            _t("Un peu moins rapide que llama.cpp utilisé directement, surtout avec les modèles à experts."),
            _t("Reçoit les nouveaux modèles et les optimisations avec un peu de retard."),
            _t("Un service de plus qui tourne en arrière-plan."),
        )

    def config(self):
        return _llamacpp.read_config().get(self.id, {})

    def serveur_installe(self):
        return ollama_path()

    def dossier_defaut(self):
        if os.name == "nt":
            from .. import docker_engines

            choisi = (
                docker_engines.setting_folder_engines()
            )  # tu as choisi un dossier pour tous les moteurs : Ollama s'y installe aussi (sous-dossier ollama)
            if choisi:
                return Path(choisi) / "ollama"
        base = os.environ.get("LOCALAPPDATA")
        return Path(base) / "Programs" / "Ollama" if base and os.name == "nt" else None

    def dossier_installation(self):
        """Le dossier passé à l'installateur d'Ollama (Windows) : celui choisi pour Ollama seul, sinon le dossier des moteurs si tu en as choisi un, sinon l'emplacement habituel d'Ollama (None)."""
        propre = self.config().get("dossier")
        if propre:
            return propre
        from .. import docker_engines

        return str(self.dossier_defaut()) if os.name == "nt" and docker_engines.setting_folder_engines() else None

    def info_dossier(self):
        """Comme pour llama.cpp : où il s'installe (choisi avant l'installation, sous Windows seulement : l'installateur d'Ollama accepte un dossier) et où sont ses modèles (réglés dans l'onglet Modèles)."""
        exe = ollama_path()
        defaut = self.dossier_defaut()
        choisi = self.config().get("dossier")
        actuel = Path(exe).parent if exe else (Path(choisi) if choisi else defaut)
        if os.environ.get("LUTIN_DOCKER"):
            from .. import docker_engines

            defaut = docker_engines.ollama_folder()
            actuel = Path(exe).parent.parent if exe and defaut and str(defaut) in exe else (defaut or actuel)
        modeles = __import__("lutin.locations", fromlist=["x"]).models_folder()
        return {
            "actuel": str(actuel or ""),
            "propose": "",
            "defaut": str(defaut or ""),
            "personnalise": bool(choisi),
            "libre_go": {
                "actuel": _llamacpp.free_space(actuel),
                "propose": None,
                "defaut": _llamacpp.free_space(defaut),
            },
            "installe": exe is not None,
            "modifiable": os.name == "nt" and not os.environ.get("LUTIN_DOCKER"),
            "modeles": {"actuel": str(modeles), "libre_go": _llamacpp.free_space(modeles), "modifiable": False},
        }

    def _retenir_dossier_modeles(self):
        """Le dossier où Ollama range ses modèles AVANT une installation, s'il contient des modèles : une installation (ou une réinstallation) peut le faire retomber sur le dossier par défaut, vide."""
        try:
            from .. import locations

            dossier = locations.models_folder()
            if (Path(dossier) / "manifests").is_dir():
                locations.remember_seen_folder(dossier)
                return str(dossier)
        except (OSError, ValueError):
            pass
        return ""

    def _rendre_dossier_modeles(self, dossier):
        """Après l'installation : le même dossier de modèles est remis (configuration de Lutin + variable de l'utilisateur), si ce n'était pas le dossier par défaut d'Ollama."""
        if not dossier or Path(dossier) == Path.home() / ".ollama" / "models":
            return
        try:
            from .. import locations

            locations.set_models_folder(dossier)
        except (OSError, ValueError) as erreur:
            _m.log_event(f"Dossier des modèles d'Ollama non rétabli après l'installation ({erreur!r}).")

    def statut(self):
        actif = ollama_state()["actif"]
        installe = bool(ollama_path()) or actif
        return {
            "installe": installe,
            "actif": actif,
            "version": "",
            "mode": "gere",
            "detail": _t("Ollama répond.")
            if actif
            else (_t("Installé, mais arrêté.") if installe else _t("Pas installé.")),
        }

    def actions(self):
        if os.environ.get("LUTIN_DOCKER"):
            from .. import docker_engines

            st = self.statut()
            return docker_engines.actions_ollama(st["installe"], st["actif"], _hl.is_active())
        st = self.statut()
        hors = _hl.is_active()
        pas_installe, deja = _t("Pas installé."), _t("Déjà installé.")
        demarrer = {
            "possible": st["installe"] and not st["actif"],
            "raison": _t("Démarre Ollama.") if st["installe"] else pas_installe,
        }
        arreter = {
            "possible": st["actif"],
            "raison": _t("Arrête Ollama et libère la mémoire.") if st["actif"] else _t("Il n'est pas démarré."),
        }
        if os.name == "nt":
            unins = ollama_client.windows_uninstaller()
            gardes = _t("Tes modèles téléchargés sont gardés.")
            maj = {
                "possible": st["installe"] and not hors,
                "raison": _t(
                    "Installe la dernière version par-dessus l'actuelle (sans désinstaller) ; tes modèles, leur dossier et tes réglages sont gardés."
                )
                if st["installe"]
                else pas_installe,
            }
            if hors:
                maj["raison"] = _t("Hors ligne : aucun téléchargement.")
            return {
                "mettre_a_jour": maj,
                "installer": {
                    "possible": not st["installe"] and not hors,
                    "raison": (
                        _t("Hors ligne : aucun téléchargement.")
                        if hors
                        else _t(
                            "Télécharge l'installateur officiel, vérifie sa signature et l'installe pour toi (sans droits administrateur)."
                        )
                    )
                    if not st["installe"]
                    else deja,
                },
                "desinstaller": {
                    "possible": st["installe"] and unins is not None,
                    "raison": _t("Désinstalle Ollama. ") + gardes
                    if unins
                    else (
                        pas_installe
                        if not st["installe"]
                        else _t("Désinstalleur introuvable : utilise « Applications installées » de Windows.")
                    ),
                },
                "reinstaller": {
                    "possible": st["installe"] and unins is not None and not hors,
                    "raison": _t("Désinstalle puis réinstalle la dernière version. ") + gardes
                    if st["installe"]
                    else pas_installe,
                },
                "demarrer": demarrer,
                "arreter": arreter,
            }
        if sys.platform == "darwin":
            installer = _t("Télécharge Ollama sur https://ollama.com/download, puis ouvre-le.")
            retirer = _t("Glisse l'application Ollama dans la corbeille.")
        else:
            installer = _t(
                "Sous Linux, l'installation demande les droits administrateur : lance dans un terminal « {} »."
            ).format(ollama_client.COMMAND_LINUX)
            retirer = _t(
                "Sous Linux, la désinstallation demande les droits administrateur : suis la procédure de https://docs.ollama.com/linux#uninstall."
            )
        return {
            "mettre_a_jour": {
                "possible": False,
                "raison": _t("Relance la commande d'installation dans un terminal.")
                if st["installe"]
                else pas_installe,
            },
            "installer": {"possible": False, "raison": deja if st["installe"] else installer},
            "desinstaller": {"possible": False, "raison": retirer if st["installe"] else pas_installe},
            "reinstaller": {
                "possible": False,
                "raison": _t("Relance la commande d'installation dans un terminal.")
                if st["installe"]
                else pas_installe,
            },
            "demarrer": demarrer,
            "arreter": arreter,
        }

    def faire(self, action, progression):
        a = self.actions().get(action) or {}
        if not a.get("possible"):
            raise ValueError(a.get("raison") or _t("Action impossible avec ce moteur."))
        if os.environ.get("LUTIN_DOCKER"):
            from .. import docker_engines

            try:
                gpus = getattr(_moteurs.CONTEXT["profil"](), "gpus", None) or []
                docker_engines.do_ollama(
                    action,
                    progression,
                    lambda: ollama_state()["actif"],
                    rocm=any(getattr(g, "fabricant", "") == "amd" for g in gpus),
                )
            finally:
                CAPABILITIES.clear()
            return
        cache = Path(tempfile.gettempdir()) / "lutin-ollama"
        dossier_modeles = (
            self._retenir_dossier_modeles() if action in ("mettre_a_jour", "reinstaller", "installer") else ""
        )
        try:
            if action == "demarrer":
                progression(_t("Démarrage d'Ollama…"), 0, 0)
                _m.start_ollama()
            elif action == "arreter":
                _m.stop_ollama()
            elif action == "mettre_a_jour":
                progression(_t("Arrêt d'Ollama…"), 0, 0)
                _m.stop_ollama()
                ollama_client.install_windows(
                    cache, progression
                )  # par-dessus l'existant : le même dossier, rien n'est désinstallé
                self._rendre_dossier_modeles(dossier_modeles)
                _m.start_ollama()
            elif action in ("desinstaller", "reinstaller"):
                progression(_t("Arrêt d'Ollama…"), 0, 0)
                _m.stop_ollama()
                progression(_t("Désinstallation…"), 0, 0)
                ollama_client.uninstall_windows()
                if action == "reinstaller":
                    ollama_client.install_windows(cache, progression, dossier=self.dossier_installation())
                    self._rendre_dossier_modeles(dossier_modeles)
                    _m.start_ollama()
            elif action == "installer":
                ollama_client.install_windows(cache, progression, dossier=self.dossier_installation())
                self._rendre_dossier_modeles(dossier_modeles)
                _m.start_ollama()
        except ollama_client.OllamaError as e:
            raise ValueError(str(e))
        CAPABILITIES.clear()

    def telechargeable(self):
        if _hl.is_active():
            return {"possible": False, "raison": _t("Hors ligne : aucun téléchargement."), "genre": "bibliotheque"}
        return {
            "possible": True,
            "raison": _t("La bibliothèque d'Ollama : un clic par modèle."),
            "genre": "bibliotheque",
        }

    def supprimer_modele(self, nom):
        return agent.delete_model(nom)

    def actif(self):
        return ollama_state()["actif"]

    def modeles(self):
        return ollama_state()

    def capacites(self, modele):
        return ollama_capabilities(modele)

    def en_memoire(self, modele):
        return ps_ollama(modele)

    def charge_connue(self):
        return True

    def aptitudes(self):
        # Ollama lit et écrit lui-même les appels d'outils, garde tout seul le début d'une requête, accepte un schéma JSON (« format »), n'a pas de place réservée par conversation ;
        # un modèle trop gros pour la carte déborde sur le processeur au lieu d'échouer ; et Lutin sait le démarrer.
        return _aptitudes.EngineCapabilities(
            tools=_aptitudes.NATIVE,
            grammar=_aptitudes.YES,
            slots=_aptitudes.NO,
            prompt_cache=_aptitudes.AUTOMATIC,
            embeddings=_aptitudes.YES,
            token_counts=_aptitudes.YES,
            starts_on_demand=True,
            spills_to_cpu=True,
            experts_in_ram=True,
        )  # Ollama ≥ 0.30 lance llama-server, dont `--fit` place les experts ; avant, il répartit par couches

    def demarrer_sur_demande(self):
        return _m.start_ollama()

    def grille(self):
        natif = ("natif", "")
        return {
            "discuter": natif,
            "flux": natif,
            "arret": natif,
            "outils": natif,
            "reflexion": natif,
            "vision": natif,
            "embeddings": natif,
            "plusieurs_modeles": (
                "natif",
                _t("Ollama garde plusieurs modèles en mémoire et décharge les plus anciens."),
            ),
            "telechargement": natif,
            "installation": natif,
        }

    def vecteurs(self, modele, textes, delai=60):
        corps = json.dumps({"model": modele, "input": [str(t) for t in textes]}).encode("utf-8")
        req = urllib.request.Request(_m.OLLAMA + "/api/embed", data=corps, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=delai) as r:
            donnees = json.loads(r.read().decode("utf-8"))
        liste = donnees.get("embeddings")
        if (
            not isinstance(liste, list)
            or len(liste) != len(textes)
            or not all(isinstance(v, list) and v for v in liste)
        ):
            raise ValueError(_t("Réponse d'embeddings inattendue."))
        return liste

    def chat(self, corps, delai=60):
        return agent.ollama_json("/api/chat", corps, delai)

    def chat_flux(self, corps, delai=900):
        req = urllib.request.Request(
            _m.OLLAMA + "/api/chat",
            data=json.dumps(with_keep_alive(corps)).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        return _OllamaStream(
            urllib.request.urlopen(req, timeout=delai)
        )  # l'erreur de connexion ou HTTP est levée ici, chez l'appelant


def ollama_state():
    """Ollama lui-même : ses modèles installés et s'il répond (voir etat_moteur pour le moteur choisi)."""
    try:
        tags = agent.ollama_json("/api/tags", None, 3)
        return {
            "actif": True,
            "installes": [m["name"] for m in tags.get("models", [])],
            "tailles": {m["name"]: int(m.get("size") or 0) for m in tags.get("models", [])},
        }
    except (urllib.error.URLError, OSError, ValueError):
        return {"actif": False, "installes": [], "tailles": {}}


def ollama_path():
    if os.environ.get("LUTIN_DOCKER"):
        from .. import docker_engines

        return docker_engines.path_ollama()  # celui que Lutin a installé dans le dossier des moteurs (volume)
    exe = shutil.which("ollama")
    if exe:
        return exe
    if (
        os.environ.get("LUTIN_TESTS") == "1"
    ):  # tests never look at the real machine's standard install folders (tests/context.py also removes Ollama from the PATH)
        return ""
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")):
        c = Path(base) / "Programs" / "Ollama" / "ollama.exe" if base else None
        if c and c.is_file():
            return str(c)
    return ""
