"""Les moteurs de modèles : ce qui fait réellement tourner un modèle de langage derrière Lutin.

Lutin parlait directement à Ollama. Cette couche met un nom sur ce que Lutin demande à un moteur, pour qu'un autre (llama.cpp server, LM Studio, vLLM, Strata… par leur interface compatible OpenAI)
prenne la place d'Ollama sans toucher au reste : conversation, outils, mémoire, missions, connecteurs.

Ce qu'un moteur sait faire (`Moteur`) :
  - discuter en flux continu (`chat_flux`) ou d'un coup (`chat`) : les messages vont et viennent dans le format d'Ollama (messages, outils, flux d'évènements {message, done, …}) ; un moteur d'un
    autre genre traduit à ses frontières ;
  - dire s'il répond (`actif`), quels modèles il propose (`modeles`), ce qu'un modèle sait faire (`capacites`) et la mémoire qu'il prend (`en_memoire`) ;
  - se décrire (`points_forts`, `points_faibles`, `description`) et dire ce qui est POSSIBLE avec lui (`actions`) : installer, désinstaller, réinstaller, démarrer, arrêter, télécharger ou supprimer
    un modèle. La page ne montre que ce qui est possible, avec la raison de ce qui ne l'est pas (Docker, système, droits) ;
  - faire ces actions en tâche de fond (`lancer_tache`), dont l'avancement est montré dans la barre d'état.
Aucune dépendance, et aucun import de core.py (pas de cycle) : le moteur Ollama est défini dans agent.py, à côté des fonctions qu'il enveloppe."""

import os
import queue
import socket
import sys
import threading
import time

from . import engine_capabilities

OLLAMA = "ollama"
LLAMACPP = "llamacpp"
OPENAI = "openai"  # a server reached by its address alone
EXLLAMAV3 = "exllamav3"
LMSTUDIO = "lmstudio"
COLIBRI = "colibri"
# The servers Lutin installs and starts itself, each an engine of its own (ADR 0020). Before, they were a choice (`serveur`) inside the settings of the
# `openai` engine; such an old setting is read as the engine it names (see `chosen_id`), without rewriting anything.
MANAGED_SERVERS = (EXLLAMAV3, LMSTUDIO, COLIBRI)
LOCK = threading.Lock()
# La grille de capacités : pour chaque fonction, ce que le moteur fait « natif » (il le fait lui-même), « adapte » (Lutin traduit ou complète), « non » (impossible) ou « non_teste » (pas vérifié).
# La suite de conformité (tests/test_conformite_moteurs.py) vérifie chaque case « natif » ou « adapte » contre un faux serveur : la grille ne ment pas.
FUNCTIONS = (
    "discuter",
    "flux",
    "arret",
    "outils",
    "reflexion",
    "vision",
    "embeddings",
    "plusieurs_modeles",
    "telechargement",
    "installation",
)
STATES = ("natif", "adapte", "non", "non_teste")
ENGINES = {}  # identifiant -> instance (voir enregistrer)
TASKS = {}  # identifiant du moteur -> {action, statut, texte, fait, total, erreur, debut}
ACTIONS = ("installer", "desinstaller", "reinstaller", "demarrer", "arreter", "mettre_a_jour")
# Ce que les moteurs ont besoin de savoir de Lutin sans l'importer (rempli par agent.py) : le dossier des données, Docker, le mode hors ligne, le profil de la machine.
CONTEXT = {
    "donnees": lambda: None,
    "en_docker": lambda: False,
    "hors_ligne": lambda: False,
    "profil": lambda: None,
    "profil_attendu": None,
    "dossier_ollama": lambda: None,
}


def is_local(adresse):
    """L'adresse désigne-t-elle cette machine (127.0.0.1, localhost, ::1) ?"""
    import re

    return bool(re.match(r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?(/|$)", str(adresse or ""), re.I))


class Engine:
    """L'interface commune. Les attributs décrivent le moteur pour la page ; les méthodes sont ce que Lutin lui demande."""

    id = ""
    nom = ""
    genre = ""  # « ollama » ou « openai » (llama.cpp, LM Studio, vLLM, Strata…)
    gere_modeles = False  # vrai : Lutin peut télécharger et supprimer des modèles par ce moteur
    description = ""
    points_forts = ()
    points_faibles = ()
    adresse_modifiable = False  # vrai : l'adresse du moteur se règle dans la page (moteur externe)

    # -- ce que Lutin demande pour discuter
    def actif(self):
        """Le moteur répond-il ?"""
        raise NotImplementedError

    def modeles(self):
        """{actif, installes: [noms], tailles: {nom: octets}} : les modèles que le moteur propose."""
        raise NotImplementedError

    def capacites(self, modele):
        """Ensemble des capacités du modèle (« tools », « thinking », « vision »…), ou None si le moteur ne le dit pas."""
        return

    def en_memoire(self, modele):
        """{taille, vram} si le modèle est chargé, sinon None."""
        return

    def charge_connue(self):
        """Vrai si `en_memoire` sait dire « chargé » de « pas chargé » : sinon son None veut dire « le moteur ne le dit pas », et la page n'affiche rien plutôt que de se tromper."""
        return False

    def cache_reserve(self, modele, ctx):
        """Octets que le moteur réserve sur la carte, au chargement, pour le cache d'une fenêtre de `ctx` jetons, quand il ne sait pas déborder sur le processeur (le garde-fou
        les compte avec les poids). 0 : le moteur ne réserve rien de tel, ou il déborde au lieu d'échouer."""
        return 0

    def chat(self, corps, delai=60):
        """Une réponse complète (sans flux) : renvoie le dictionnaire de la réponse, au format d'Ollama."""
        raise NotImplementedError

    def chat_flux(self, corps, delai=900):
        """Gestionnaire de contexte qui rend les évènements d'une réponse en flux, au format d'Ollama ({message, done, …} ; {error} en cas d'erreur). Fermer le gestionnaire coupe la génération."""
        raise NotImplementedError

    # -- ce que la page demande pour gérer le moteur
    def statut(self):
        """{installe, actif, version, detail} : l'état du moteur lui-même."""
        return {"installe": True, "actif": bool(self.actif()), "version": "", "detail": ""}

    def actions(self):
        """{action: {possible: bool, raison: texte}} pour chaque action de ACTIONS. « raison » dit pourquoi une action n'est pas possible (ou ce qu'elle fait)."""
        return {a: {"possible": False, "raison": ""} for a in ACTIONS}

    def faire(self, action, progression):
        """Fait une action de `actions()` ; `progression(texte, fait, total)` montre l'avancement. Lève ValueError avec un message clair en cas d'échec."""
        raise ValueError("Action impossible avec ce moteur.")

    def grille(self):
        """{fonction: (état, note)} pour chaque fonction de FONCTIONS : ce que ce moteur fait, et comment (voir ETATS). Par défaut, rien n'est vérifié."""
        return dict.fromkeys(FUNCTIONS, ("non_teste", ""))

    def aptitudes(self):
        """Ce que la BOUCLE de l'agent doit savoir pour piloter ce moteur (engine_capabilities.EngineCapabilities) : comment les appels d'outils arrivent au modèle,
        si le début d'une requête est relu, ce qui arrive quand le modèle ne tient pas dans la mémoire vidéo, si la boucle peut démarrer le moteur.
        Par défaut, rien n'est supposé. La grille ci-dessus dit, elle, ce qu'une personne peut faire avec le moteur."""
        return engine_capabilities.CAUTIOUS

    def demarrer_sur_demande(self):
        """Démarre le moteur quand la boucle constate qu'il ne répond pas. Appelé seulement pour un moteur dont les aptitudes disent `starts_on_demand`.
        Lève ValueError, avec un message clair, quand le démarrage est impossible."""
        raise ValueError("Ce moteur ne se démarre pas tout seul.")

    def vecteurs(self, modele, textes, delai=60):
        """Les vecteurs (listes de nombres) de ces textes, pour la recherche par le sens. Lève ValueError si le moteur ne sait pas."""
        raise ValueError("Ce moteur ne fournit pas d'embeddings.")

    def telechargeable(self):
        """Décrit comment obtenir des modèles avec ce moteur : {possible, raison, genre} (genre : « bibliotheque », « huggingface », « aucun »)."""
        return {"possible": False, "raison": "", "genre": "aucun"}

    def supprimer_modele(self, nom):
        raise ValueError("Ce moteur ne supprime pas ses modèles depuis Lutin.")

    def compatibilite(self):
        """(possible, raison) : ce moteur peut-il tourner sur CETTE machine ? D'après le catalogue signé (systèmes, Docker, fabricant de carte graphique, engine_catalog.compatibility).
        Un moteur absent du catalogue, ou une machine pas encore mesurée, n'est jamais écarté : la carte le montre, l'installation dira le reste."""
        try:
            from . import engine_catalog

            entree = engine_catalog.entry(self.id)
            if not entree:
                return True, ""
            profil = CONTEXT["profil"]()
            fabricants = (
                None if profil is None else {getattr(g, "fabricant", "") for g in (getattr(profil, "gpus", None) or [])}
            )
            systeme = "windows" if os.name == "nt" else ("macos" if sys.platform == "darwin" else "linux")
            if fabricants is None:
                entree = dict(
                    entree, materiel=[]
                )  # cartes pas encore connues : seul ce qui ne dépend pas d'elles écarte
            return engine_catalog.compatibility(entree, systeme, bool(CONTEXT["en_docker"]()), fabricants or set())
        except Exception:  # noqa: BLE001  (la page ne dépend jamais du catalogue pour s'afficher)
            return True, ""

    def fiche(self):
        """La fiche du moteur d'après le catalogue signé (description, forces, faiblesses, site, version testée), ou None : alors les textes écrits dans le code servent."""
        try:
            from . import engine_catalog

            return engine_catalog.engine_card(self.id)
        except Exception:  # noqa: BLE001  (la page ne dépend jamais du catalogue pour s'afficher)
            return None

    def vue(self, courant=False):
        """Ce que la page affiche."""
        f = self.fiche() or {}
        return {
            "id": self.id,
            "nom": self.nom,
            "genre": self.genre,
            "gere_modeles": self.gere_modeles,
            "description": f.get("description") or self.description,
            "courant": bool(courant),
            "points_forts": f.get("points_forts") or list(self.points_forts),
            "points_faibles": f.get("points_faibles") or list(self.points_faibles),
            "adresse_modifiable": self.adresse_modifiable,
            "site": f.get("site", ""),
            "version_testee": f.get("version_testee", ""),
            "remarque": f.get("remarque", ""),
            "source_fiche": "catalogue" if f else "code",
            "grille": [
                {"fonction": f, "etat": e, "note": n}
                for f, (e, n) in ((f, self.grille().get(f, ("non_teste", ""))) for f in FUNCTIONS)
            ],
        }


def abandon(reponse):
    """Coupe net une connexion HTTP en cours de lecture, même si un autre fil est bloqué dessus : le serveur de modèle voit la connexion se fermer et arrête de générer."""
    try:
        reponse.fp.raw._sock.shutdown(socket.SHUT_RDWR)
    except (AttributeError, OSError, ValueError):
        pass


class InterruptibleStream:
    """Les évènements d'une réponse en flux, lus dans un fil à part pour que le bouton Arrêter marche TOUJOURS : l'ouverture de la connexion (un modèle qui charge peut mettre des minutes à répondre)
    comme la lecture (un modèle qui se fige). `ouvrir()` rend le gestionnaire de flux du moteur ; `stop` est l'évènement du bouton Arrêter. Quand il est levé, la connexion est coupée et un évènement
    {"__stop__": True} est rendu : l'appelant le voit comme n'importe quel autre arrêt. Les erreurs du moteur (HTTP, réseau) sont relevées chez l'appelant, comme avant."""

    def __init__(self, ouvrir, stop, sondage=0.4):
        self.ouvrir, self.stop, self.sondage = ouvrir, stop, sondage
        self.file, self.flux, self.fini = queue.Queue(), None, False

    def _lire(self):
        try:
            self.flux = self.ouvrir()
            if self.fini:
                self.abandonner()
                try:
                    self.flux.__exit__(None, None, None)  # libère ce que le moteur compte (réponses en cours)
                except Exception:  # noqa: BLE001
                    pass
                return
            with self.flux:
                for e in self.flux:
                    self.file.put(("e", e))
            self.file.put(("fin", None))
        except BaseException as erreur:  # noqa: BLE001  (relevée chez l'appelant)
            self.file.put(("err", erreur))

    def __enter__(self):
        threading.Thread(target=self._lire, daemon=True, name="flux-moteur").start()
        return self

    def __exit__(self, *_):
        self.fini = True
        self.abandonner()
        return False

    def abandonner(self):
        reponse = getattr(self.flux, "reponse", None)
        if reponse is not None:
            abandon(reponse)

    def __iter__(self):
        while True:
            try:
                genre, valeur = self.file.get(timeout=self.sondage)
            except queue.Empty:
                if self.stop is not None and self.stop.is_set():
                    self.fini = True
                    self.abandonner()
                    yield {"__stop__": True}
                    return
                continue
            if genre == "e":
                yield valeur
            elif genre == "fin":
                return
            else:
                raise valeur


def save(moteur):
    with LOCK:
        ENGINES[moteur.id] = moteur
    return moteur


def entries():
    with LOCK:
        return list(ENGINES.values())


def by_id(ident):
    """Le moteur de cet identifiant ; Ollama si l'identifiant est inconnu ou vide (un réglage ancien ne doit jamais empêcher de discuter)."""
    with LOCK:
        return ENGINES.get(ident) or ENGINES.get(OLLAMA)


def valid(ident):
    with LOCK:
        return ident in ENGINES


def chosen_id(stored, legacy_server=""):
    """The engine a stored `moteur` setting names. `openai` with the old `serveur` setting of that engine set to one of MANAGED_SERVERS is that server:
    it was chosen in a select inside the settings of the `openai` engine before ADR 0020. Nothing is rewritten here."""
    stored = str(stored or OLLAMA)
    legacy_server = str(legacy_server or "")
    return legacy_server if stored == OPENAI and legacy_server in MANAGED_SERVERS else stored


# --------------------------------------------------------------------------- tâches de fond d'un moteur (installation, désinstallation, démarrage…)


def task(ident):
    with LOCK:
        return dict(TASKS.get(ident) or {})


def all_tasks():
    with LOCK:
        return {k: dict(v) for k, v in TASKS.items()}


class TaskCancelled(ValueError):
    """L'utilisateur a annulé l'opération en cours (installation, mise à jour, téléchargement). Ce qui était déjà téléchargé est gardé : relancer reprend où ça s'était arrêté."""


def cancel_task(ident):
    """Demande l'arrêt de l'opération en cours de ce moteur. True si une opération tournait."""
    with LOCK:
        t = TASKS.get(ident)
        if t and t.get("statut") == "en cours":
            t["annule"] = True
            return True
    return False


END_RESULT_S = 25  # un résultat réussi reste affiché ce temps dans la barre du haut
END_ERROR_S = 600  # une erreur y reste plus longtemps (jusqu'à ce qu'on la ferme)


def recent_ends(maintenant=None):
    """Les opérations de moteur terminées depuis peu : [{id, nom, statut (termine | erreur), action, texte}] pour la barre du haut. Rien ne disparaît sans avoir dit comment ça s'est fini."""
    maintenant = maintenant or time.time()
    with LOCK:
        sortie = []
        for ident, t in TASKS.items():
            if ident not in ENGINES or not t.get("fin"):
                continue
            age = maintenant - t["fin"]
            if t.get("statut") == "termine" and t.get("resultat") and age < END_RESULT_S:
                sortie.append(
                    {
                        "id": ident,
                        "nom": ENGINES[ident].nom,
                        "statut": "termine",
                        "action": t.get("action", ""),
                        "texte": t["resultat"],
                        "fin": t["fin"],
                    }
                )
            elif t.get("statut") == "erreur" and age < END_ERROR_S:
                sortie.append(
                    {
                        "id": ident,
                        "nom": ENGINES[ident].nom,
                        "statut": "erreur",
                        "action": t.get("action", ""),
                        "texte": t.get("erreur", ""),
                        "fin": t["fin"],
                    }
                )
        return sortie


def launch_task(moteur, action, executer=None, synchrone=False):
    """Lance `moteur.faire(action, progression)` dans un fil (ou tout de suite si `synchrone`, pour les tests). Une seule tâche à la fois par moteur."""
    with LOCK:
        en_cours = TASKS.get(moteur.id)
        if en_cours and en_cours.get("statut") == "en cours":
            raise ValueError("Une opération est déjà en cours avec ce moteur : attends sa fin.")
        TASKS[moteur.id] = {
            "action": action,
            "statut": "en cours",
            "texte": "",
            "fait": 0,
            "total": 0,
            "erreur": "",
            "debut": time.time(),
        }

    def progression(texte="", fait=0, total=0):
        with LOCK:
            if TASKS[moteur.id].get("annule"):
                raise TaskCancelled("Opération annulée : ce qui est déjà téléchargé est gardé, relance pour reprendre.")
            TASKS[moteur.id].update({"texte": str(texte), "fait": int(fait or 0), "total": int(total or 0)})
            if texte:
                TASKS[moteur.id]["dernier"] = str(texte)

    def travail():
        try:
            (executer or moteur.faire)(action, progression)
            with LOCK:
                # le résultat reste lisible un moment dans la barre du haut : « Installé : Colibri 2.1.0 » ne doit pas disparaître sans un mot
                TASKS[moteur.id].update(
                    {
                        "statut": "termine",
                        "resultat": TASKS[moteur.id].get("dernier", ""),
                        "texte": "",
                        "fait": 0,
                        "total": 0,
                        "fin": time.time(),
                    }
                )
            try:
                from . import engine_updates

                engine_updates.forget(
                    moteur.id
                )  # la version installée a peut-être changé : le prochain contrôle refera le constat
            except Exception:  # noqa: BLE001  (sans importance pour la tâche)
                pass
        except Exception as erreur:  # noqa: BLE001  (l'échec est montré dans la page, jamais une trace)
            with LOCK:
                cause = erreur
                while cause is not None and not isinstance(cause, TaskCancelled):
                    cause = cause.__cause__ or cause.__context__
                if cause is not None:
                    TASKS[moteur.id].update({"statut": "annule", "erreur": "", "texte": "", "fait": 0, "total": 0})
                else:
                    TASKS[moteur.id].update({"statut": "erreur", "erreur": str(erreur)[:500], "fin": time.time()})

    if synchrone:
        travail()
    else:
        threading.Thread(target=travail, daemon=True, name="moteur-" + moteur.id).start()
    return task(moteur.id)
