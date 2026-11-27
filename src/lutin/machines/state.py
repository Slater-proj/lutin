"""State shared by the machines package: constants, the errors raised to the routes, the in-memory tables (probes,
wakes, lists of other machines) and the files of the data folder (`noeud.json`, `machines.json`, `machines.log`).

The tables are module-level objects mutated in place, never rebound: every submodule and the package share the same
objects. Tests point `FOLDER` at a temporary folder (`machines.state.FOLDER`)."""

import json
import re
import threading
import time
from pathlib import Path


STATES = ("injoignable", "reveil_envoye", "joignable", "operationnel")
CODE_TTL_S = 300
MAX_CODES = 3
PROBE_TTL_S = 10  # un constat d'état est gardé ce temps : pas de sonde à chaque message
WAKE_PROBE_TIMEOUT_S = 3.0
ON_CHECK_S = 4  # « le système de la machine répond-il ? » est regardé au plus toutes les 4 s pendant un réveil
WAITING_PROBE_TTL_S = 2  # une machine pas encore opérationnelle (éteinte, qui démarre) est resondée vite : on la voit s'allumer sans attendre
PROBE_TIMEOUT_S = 1.5
PROBE_INFO_WAIT_S = 0.4  # ce que le nœud attend ses informations lentes (PowerShell) avant de répondre à une sonde : bien moins que DELAI_SONDE_S, sinon la sonde abandonne avant la réponse
RE_MAC = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")
RE_ID = re.compile(r"^[0-9a-f]{32}$")
CHAT_KEYS = (
    "model",
    "messages",
    "tools",
    "options",
    "think",
    "format",
    "stream",
    "keep_alive",
)  # ce que le nœud accepte de transmettre à son moteur


class UnknownMachine(ValueError):
    """Aucune machine appairée n'a cet identifiant (rien n'a été tenté)."""


class MachineRefused(ValueError):
    """L'autre machine a répondu non : code refusé, droit qu'elle n'accorde pas, autorisation retirée."""


class MachineUnreachable(ValueError):
    """L'autre machine ne répond pas (éteinte, mauvaise adresse, réseau)."""


class MachineError(ValueError):
    """L'autre machine a répondu autre chose que ce qui était attendu."""


# Ce sont des ValueError : la route historique (/api/machines-*) les renvoie en 400 comme avant ; /api/v1 en tire un statut distinct (ADR 0016).

FOLDER = None  # les tests le remplacent ; sinon le dossier de données de Lutin
LOCK = threading.RLock()
CODES = {}  # code (chiffres) -> instant d'expiration
PROBES = {}  # id de machine -> (instant, résultat)
LAST_STATE = {}  # id de machine -> dernier état journalisé
WAKING = {}  # id de machine -> instant du dernier paquet de réveil envoyé
WAKE_FAILED = {}  # id de machine -> texte : le réveil n'a pas abouti dans le délai (cinq minutes) ; effacé au prochain réveil ou dès que la machine répond
POWERED_ON = {}  # id de machine -> (instant, verdict) : « le système répond » constaté pendant un réveil (gardé quelques secondes : la vérification coûte une ou deux secondes)
ON_SINCE = {}  # id de machine -> instant où elle a été vue allumée pour la première fois pendant ce réveil


HAS_ANSWERED = {}  # machines dont Lutin a répondu pendant ce réveil (pour dire « il redémarre » s'il disparaît de nouveau)
ANSWERED = {}  # id de machine -> instant où Lutin a répondu pour la première fois pendant ce réveil (sans interruption depuis)
STABLE_ANSWER_S = 25  # le réveil n'est « fini » que quand Lutin répond sans interruption depuis ce temps : un Lutin qui redémarre juste après avoir répondu ne fait pas retomber la machine à « éteinte »
_WAKES_RESUMED = {"fait": False}
NODE_INFO = {}  # adresse locale -> (instant, infos du nœud)
INFO_RUNNING = {}  # adresse locale -> évènement : un calcul d'infos est en cours
REMOTES = {
    "t": 0.0,
    "v": [],
    "en_cours": False,
}  # modèles des autres machines, pour la liste de choix (voir modeles_distants)
SHUTDOWN = {}  # id de machine -> instant où on lui a demandé de s'éteindre (le suivi « extinction » de la page)
REMOTE_UPDATE = {}  # id de machine -> (instant, version d'avant) : une mise à jour lui a été demandée
SYNC = {}  # id de machine -> {"modeles": bool, "conv": bool} : ce qui a été relu depuis qu'elle répond
SHUTDOWN_TIMEOUT_S = 150
SYNC_TIMEOUT_S = 90
UPDATE_TIMEOUT_S = 400
REMOTE_CAPABILITIES = {}  # (id de machine, modèle) -> (instant, capacités)


def folder():
    if FOLDER is not None:
        return Path(FOLDER)
    from .. import core as _m

    return Path(_m.DATA)


def _read(nom, defaut):
    from .. import storage

    return storage.read_json(
        folder() / nom, defaut
    )  # relu un instant plus tard quand Windows le tient (en cours de remplacement)


def _write(nom, valeur):
    from .. import storage

    storage.write_atomic(
        folder() / nom, json.dumps(valeur, ensure_ascii=False, indent=1)
    )  # un fichier temporaire à soi, remplacement réessayé


def log_event(texte):
    """Une ligne dans machines.log (sans donnée de conversation)."""
    try:
        d = folder()
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "machines.log", "a", encoding="utf-8") as f:
            f.write("{} {}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), texte))
    except OSError:
        pass


def read_log(n=30):
    """Les dernières lignes du journal des machines."""
    try:
        return (folder() / "machines.log").read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    except OSError:
        return []


CONVERSATIONS = {"t": 0.0, "v": [], "en_cours": False}
