"""Le moteur de Lutin : un agent de conversation (comme Claude Code) branché sur un modèle local (Ollama).

Il sait lister / lire / chercher dans un dossier de travail choisi par l'utilisateur, écrire ou modifier un fichier (sauvegarde automatique + accord demandé,
avec les différences), lancer une commande (accord demandé, sauf lectures simples), garder des notes durables, chercher sur le web si la case est cochée.
Contexte durable, comme un CLAUDE.md : memoire/CONTEXTE.md (consignes, modifiables à la main) + memoire/MEMOIRE.md (notes de l'assistant).
Les conversations sont gardées dans le dossier de données ; quand elles deviennent trop longues, le début est résumé par le modèle.

Tout est local. Bibliothèque standard seulement. Le lanceur (lutin.startup) fixe les dossiers et le niveau de sécurité avant de démarrer le serveur.
"""

import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import socket
from pathlib import Path

from . import __version__ as _VERSION_LUTIN
from . import app_context as _context
from . import bench as _bench
from . import model_catalog as _catalogue
from . import config as _config
from . import tool_settings as _reglages_outils
from . import security as _sec
from .i18n import t as _t
from .ollama_client import Ollama as _Ollama  # noqa: F401  (client_banc et les tests s’en servent par ce module)

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
# Read once from the environment by the application context (ADR 0014); these names read and write it (see _context.bind below).
_SETTINGS = _context.current().settings
ROOT = _SETTINGS.root  # le dossier de travail : la seule partie du disque que l'assistant peut lire et modifier
DATA = _SETTINGS.data
MEMORY = _SETTINGS.memory
OLLAMA = _SETTINGS.ollama_url
TOOL_URL = (
    _SETTINGS.tool_url
)  # extension facultative (outil d'images) : sans adresse, ses outils ne sont pas proposés au modèle
PORT = _SETTINGS.port
VERSION = _VERSION_LUTIN
TOKEN = secrets.token_hex(16)  # écrit dans la page : protège contre les requêtes venant d'autres sites
CONSOLE_TOKEN = secrets.token_hex(
    16
)  # écrit dans un fichier réservé à l'utilisateur : sert à la ligne de commande (lutin chat), n'est jamais dans la page

# Sécurité : le lanceur remplace ces valeurs avant de démarrer le serveur (voir lutin.security).
SECURITY = _sec.Security()
DEVICES = _sec.Devices()
PIN_LIMITER = _sec.RateLimiter(10, 60)
IP_LAN = ""
MODEL_CHECKER = None  # fonction(portee) -> propositions de modèles ; fournie par le lanceur (boutons « chercher » de l'onglet Modèles)

# Modèles proposés : le catalogue livré avec Lutin (lutin/data/modeles.json), pas du code. Le lanceur peut y ajouter une copie plus récente.
_CATALOGUE = _catalogue.load(_SETTINGS.catalogue)
MODELS = [
    {
        "id": m["id"],
        "nom": m["nom"],
        "phrase": m["phrase"],
        "go": m["go"],
        "role": max(m["notes"], key=m["notes"].get),
        "avance": bool(m.get("avance")),
        "avertissement": m.get("avertissement", ""),
        "licence": m["licence"],
        "capacites": m["capacites"],
    }
    for m in _CATALOGUE["modeles"]
]
DEFAULT_SETTINGS = {
    "modele": _SETTINGS.default_model,
    "avance": False,
    "num_ctx": 24576,
    "temperature": 0.6,
    "reflexion": False,
    "auto_ecriture": False,
    "auto_commandes": False,
    "mode": "polyvalent",
    "num_predict": 0,
    "tours_max": 14,
    "web": True,
    "top_p": None,
    "top_k": None,
    "min_p": None,
    "repeat_penalty": None,  # None = valeur conseillée pour la famille du modèle (voir profil_echantillonnage)
    "garde_ressources": True,
    "seuil_ram_go": 3.0,
    "seuil_disque_go": 10.0,
    "plafond_donnees_go": 2.0,
    "limite_ram_commande_go": 0.0,
    "budget_go": 0.0,  # budget_go : la mémoire que le mainteneur de la machine accepte de remplir avec un modèle (0 = calculée d'après la machine)
    "liberer_si_comfy": True,
    "rappels_auto": "scenario",
    "num_thread": None,
    "garde_min": None,
    "essai_a_blanc": False,
    "copie_conversations": False,
    "conseil_machine": True,
    "routage": False,
    "cluster": None,
    "moteur": "ollama",
    "machine": "",
    "modeles_par_moteur": {},
    "modele_annexe": "",
    "reflexion_tours": "toujours",
    "memoire_longue": "fichier",
    "fiche_part": 10,
    "fiche_scribe": True,
    "recherche_sens": False,
    "modele_embeddings": "nomic-embed-text",
}  # charge de la machine : cœurs du processeur utilisés et minutes de garde du modèle en mémoire (None = automatique)          # rappels_auto : « scenario » (mode scénariste seulement), « toujours » ou « jamais »
from .settings_bounds import (  # noqa: F401  (moved to settings_bounds.py: core re-exports its names)
    REMINDER_CHOICES,
    LOAD_BOUNDS,
    RESOURCE_BOUNDS,
    clean_resources,
    SAMPLING_BOUNDS,
    clean_sampling,
    sampling_profile,
    model_options,
    sampling_options,
)


DEFAULT_SETTINGS.update(_reglages_outils.DEFAULTS)


ENV_OLLAMA = {"OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0", "OLLAMA_KEEP_ALIVE": "5m"}
MAX_TURNS = 14
MAX_TASK_AGE = 3  # réponses de suite sans mise à jour avant que la liste de tâches soit fermée (le modèle est parti sur autre chose)
RESOURCE_GUARD = (
    _SETTINGS.resource_guard
)  # désactivé dans les tests (qui ne doivent pas dépendre de l'état réel de la machine)
AUTO_START = (
    _SETTINGS.auto_start
)  # démarre Ollama tout seul s'il est arrêté au moment d'une demande (désactivé dans les tests)
_context.bind(
    __name__,
    {
        "ROOT": "root",
        "DATA": "data",
        "MEMORY": "memory",
        "OLLAMA": "ollama_url",
        "TOOL_URL": "tool_url",
        "PORT": "port",
        "RESOURCE_GUARD": "resource_guard",
        "AUTO_START": "auto_start",
    },
)
READ_MAX = 7000
OUTPUT_MAX = 9000


def build_read_commands(posix, en_plus=()):
    """Les lectures simples lancées sans accord : git en lecture, echo, et les commandes de lecture du système (dir / type / where sous Windows ; ls / cat / pwd / which ailleurs).
    `en_plus` : des commandes sûres ajoutées par l'utilisateur (Réglages > Outils), déjà validées : la commande exacte, ou suivie d'arguments sans enchaînement."""
    a = r"[^|&;<>`$\x00-\x08\x0a-\x1f]"  # un argument : ni enchaînement, ni redirection, ni substitution, ni retour à la ligne (pour sh, une seconde commande)
    commun = r"git (status|diff|log|show|branch|ls-files)\b" + a + r"*|python -V|echo " + a + "*"
    systeme = (
        (r"ls\b" + a + r"*|cat " + a + r"+|pwd|which " + a + "+")
        if posix
        else (r"dir\b" + a + r"*|type " + a + r"+|where " + a + "+")
    )
    perso = "".join("|" + re.escape(c) + r"(?: " + a + "+)?" for c in en_plus)
    return re.compile(
        "^(" + commun + "|" + systeme + perso + r")\Z", re.I
    )  # \Z et non $ : « $ » accepte un retour à la ligne final


# Cette liste blanche n'est qu'un premier filtre : ce qui la passe est ensuite relu argument par argument et lancé SANS shell (voir lutin.safe_commands, outils.plan_lecture).
READ_COMMANDS = build_read_commands(os.name != "nt")
COMMANDS_WITHOUT_APPROVAL = ()  # les commandes que l'utilisateur a déclarées sûres (Réglages > Outils), posées par reglages_outils.appliquer
IGNORED_FOLDERS = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    ".idea",
    ".vscode",
    "dist",
    "build",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "target",
}
BASE_IGNORED_FOLDERS = frozenset(
    IGNORED_FOLDERS
)  # ceux de Lutin ; Réglages > Outils peut en ajouter (voir reglages_outils)
COMMAND_TIMEOUT_S = 240  # temps maximal d'une commande de l'outil « executer » (réglable : Réglages > Outils)
IGNORED_PATHS = ()  # chemins précis à sauter (en plus des noms de DOSSIERS_IGNORES)
SEARCH_TIMEOUT = 25  # secondes au plus pour une recherche (gros dossier sur le réseau)
LOG_MAX = 1_000_000


class ToolError(Exception):
    """Une erreur que le modèle doit voir et corriger (chemin refusé, fichier absent...)."""


class TurnStopped(Exception):
    """L'utilisateur a appuyé sur Arrêter (ou a fermé la page) : le tour s'arrête là."""


def log_event(texte):
    """Trace dans donnees/lutin.log (erreurs d'Ollama, d'outils...) pour pouvoir diagnostiquer après coup. Ne plante jamais."""
    try:
        f = DATA / "lutin.log"
        f.parent.mkdir(parents=True, exist_ok=True)
        if f.is_file() and f.stat().st_size > LOG_MAX:
            os.replace(str(f), str(f.with_name("lutin.log.1")))
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(
                "{} {}\n".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), " ".join(str(texte).split())[:1200])
            )
    except OSError:
        pass


def path_ignored(p):
    """Vrai si p (dans le projet) est un dossier technique à sauter (noms ignorés partout, ou chemins précis)."""
    try:
        r = Path(p).resolve().relative_to(ROOT)
    except ValueError:  # lien qui sort du projet : on ne s'en occupe pas ici (chemin_sur le refusera à la lecture)
        return True
    if any(part in IGNORED_FOLDERS for part in r.parts):
        return True
    posix = r.as_posix().lower()
    return any(posix == c or posix.startswith(c + "/") for c in IGNORED_PATHS)


from .storage import (  # noqa: F401  (déplacé dans storage.py : moteur ré-exporte ses noms)
    apply_options,
    options_write,
    options_read,
    options_clean_orphans,
    refresh_approvals,
    CACHE_CONV,
    NOTES_MARKERS,
    NOTES_MARKER,
    RE_CONV,
    RE_SKILL_DESC,
    RE_SKILL,
    _skill_file,
    conv_path,
    conv_write,
    conv_write_as_is,
    conv_exists,
    conv_read,
    conv_list,
    conv_new,
    conv_rename,
    conv_delete,
    skill_description,
    write_atomic,
    write_memory,
    write_skill,
    save_settings,
    read_json,
    read_memory,
    read_skill,
    list_skills,
    add_note,
    notes_position,
    repair_conversation,
    delete_skill,
    memory_text,
    bound_context,
    CUTS,
    CONTEXT_LIMIT,
)


def settings():
    """Les réglages en vigueur (valeurs par défaut des nouvelles conversations, et réglages de la machine). Les options propres à chaque conversation sont à part : voir donnees.options_lire."""
    r = dict(DEFAULT_SETTINGS)
    brut = read_json(DATA / "reglages.json", {})
    r.update({k: v for k, v in brut.items() if k in DEFAULT_SETTINGS})
    if (
        r.get("moteur") == "openai"
    ):  # ExLlamaV3, LM Studio or Colibri chosen inside the settings of the « openai » engine before ADR 0020: read as that engine, the file is not rewritten
        from . import engines as _mo, llamacpp_engine as _ml

        r["moteur"] = _mo.chosen_id(r["moteur"], _ml.old_server())
    r["memoire_longue"] = (
        "fichier"  # la fiche de suivi pour tous (ADR 0019) : un ancien « resume » ou « demander » enregistré vaut la fiche, le fichier n'est pas réécrit
    )
    r["num_ctx"] = max(4096, min(131072, int(r["num_ctx"])))
    r["temperature"] = max(0.0, min(2.0, float(r["temperature"])))
    r["num_predict"] = max(0, min(32768, int(r.get("num_predict", 0))))
    r["tours_max"] = max(4, min(40, int(r.get("tours_max", 14))))
    r["avance"] = bool(r.get("avance"))
    r["essai_a_blanc"] = bool(r.get("essai_a_blanc"))
    r["fiche_scribe"] = bool(r.get("fiche_scribe", True))
    r["recherche_sens"] = bool(r.get("recherche_sens"))
    if not re.match(r"^[A-Za-z0-9_./:-]{1,100}$", str(r.get("modele_embeddings") or "")):
        r["modele_embeddings"] = "nomic-embed-text"
    try:
        r["fiche_part"] = max(
            5, min(25, int(r.get("fiche_part", 10)))
        )  # part de la fenêtre de contexte que la fiche de suivi peut prendre (en %)
    except (TypeError, ValueError):
        r["fiche_part"] = 10
    _reglages_outils.clean(r)
    _reglages_outils.apply(
        r, sys.modules[__name__]
    )  # les limites des outils suivent les réglages (sans rien refaire tant qu'ils ne changent pas)
    return clean_resources(clean_sampling(r))


from . import hardware as _hardware  # noqa: E402

_hardware.USER_BUDGET = lambda: (
    settings().get("budget_go") or ""
)  # la mémoire voulue par l'utilisateur pour les modèles (voir Profil.budget_go)


from .tools import (  # noqa: F401  (déplacé dans tools.py : moteur ré-exporte ses noms)
    PendingApproval,
    BINARY_EXTENSIONS,
    TOOLS,
    PURGE,
    RE_OUTSIDE_PROJECT,
    BACKUP_DAYS,
    BOUNDED_OUTPUT,
    Buffer,
    CHECK_DONE,
    safe_path,
    safe_read_command,
    build_outside_project,
    difference,
    write_and_check,
    write_exact,
    tool_token,
    start_process,
    limit_process_memory,
    read_exact,
    read_stream,
    record_after,
    folder_bytes,
    search_tool,
    write_tool,
    document_tool,
    state_tool,
    run_tool,
    install_module_tool,
    read_tool,
    read_many_tool,
    list_tool,
    edit_tool,
    edit_many_tool,
    symbols_tool,
    walk_files,
    nearby_passage,
    line_positions,
    purge_data,
    purge_backups,
    rel,
    replace_once,
    answer_pending,
    pending_for,
    back_up,
    file_sha,
    kill_tree,
    check_js,
    check_syntax,
)


from .web import (  # noqa: F401  (déplacé dans web.py : moteur ré-exporte ses noms)
    AGENT_WEB,
    WARNING_WEB,
    DDG_URL,
    STATES_TASK,
    HtmlToText,
    DdgResults,
    TASK_SIGNS,
    WEB_MAX_BYTES,
    WEB_PAGE,
    address_result,
    normalize_tasks,
    tool_tasks,
    state_engines as etat_moteurs_recherche,
    tool_web_search,
    tool_web_read,
    check_engines as tester_moteurs_recherche,
    text_tasks,
    check_host_web,
    web_download,
)


from .project_map import (  # noqa: F401  (déplacé dans project_map.py : moteur ré-exporte ses noms)
    PLAN,
    PLAN_CACHE,
    PLAN_TIMEOUT,
    PLAN_EXT,
    PLAN_MAX,
    RE_SYM_JS,
    RE_SYM_PY,
    build_plan,
    refresh_plan,
    file_summary,
    plan_text,
)


from .recall import (  # noqa: F401  (déplacé dans recall.py : moteur ré-exporte ses noms)
    STOP_WORDS,
    RECALL,
    split_text,
    recall_label,
    format_passages,
    index_recall,
    words,
    recall_tool,
    recall_passages,
    thread_recall,
    automatic_recalls,
    recall_sources,
)


from .health import (  # noqa: F401  (déplacé dans health.py : moteur ré-exporte ses noms)
    ALERTS_SEEN,
    SIZE_CACHE,
    GB,
    VRAM_MARGIN,
    watch_loop,
    check_before_request,
    ollama_models_folder,
    disk_space,
    health_state,
    assess_health,
    gb,
    run_selftest,
    memo,
    video_memory,
    forget_measures,
    system_memory,
    threshold_level,
    watch_comfy_once,
    folder_size,
    model_size,
)


def comfy_state():
    """ComfyUI tourne-t-il, et est-il en train de générer ? (il se partage la carte graphique avec le modèle de langage)"""
    try:
        from . import local_ports

        local_ports.check(os.environ.get("COMFY_URL", "http://127.0.0.1:8188"))
        with urllib.request.urlopen(
            os.environ.get("COMFY_URL", "http://127.0.0.1:8188").rstrip("/") + "/queue", timeout=0.8
        ) as r:
            q = json.loads(r.read().decode("utf-8"))
        return {
            "actif": True,
            "en_cours": len(q.get("queue_running") or []),
            "attente": len(q.get("queue_pending") or []),
        }
    except (urllib.error.URLError, OSError, ValueError):
        return {"actif": False, "en_cours": 0, "attente": 0}


def measure_disks():
    if os.environ.get("LUTIN_DEMO"):
        disque = {"total": 931 * 10**9, "libre": 412 * 10**9, "racine": "C:\\"}
        return {"Ollama (modèles)": disque, "Projet": disque, "Données de l'assistant": disque}
    return {
        "Ollama (modèles)": disk_space(ollama_models_folder()),
        "Projet": disk_space(ROOT),
        "Données de l'assistant": disk_space(DATA),
    }


def system_measures():
    """Toutes les mesures brutes d'un coup (séparées de leur interprétation, pour pouvoir tester celle-ci). Les mesures lentes (carte graphique, ComfyUI, disques) se font en parallèle et
    sont gardées quelques secondes (sante.memo) ; la taille du dossier de données se refait en arrière-plan."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        vram, comfy, disques = (
            pool.submit(memo, "vram", video_memory),
            pool.submit(memo, "comfy", comfy_state),
            pool.submit(memo, "disques", measure_disks),
        )
        taille = pool.submit(
            folder_size, DATA
        )  # la toute première mesure d'un gros dossier (ou d'un partage réseau) peut prendre des secondes : en parallèle des autres
        ram = system_memory()
        return {
            "ram": ram,
            "vram": vram.result(),
            "comfy": comfy.result(),
            "disques": disques.result(),
            "donnees_octets": taille.result(),
        }


from .change_review import (  # noqa: F401  (déplacé dans change_review.py : moteur ré-exporte ses noms)
    GIT_STATES,
    _call_tool,
    undo_turn,
    call_tool,
    git_paths,
    search_conversations,
    pin_conversation,
    pin_message,
    delete_media,
    git_commit,
    git_state,
    git_message_of,
    read_utf8,
    undoable_manifest,
    restore_file,
    turn_review,
)


def git(args, delai=60):
    """Lance git dans le projet. Renvoie (code, sortie, erreur).
    « -c safe.directory=* » : sur un partage réseau (NAS), git refuse sinon le dossier (« dubious ownership »). Le réglage ne vaut que pour cet appel, rien n'est écrit dans ta configuration git."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    r = subprocess.run(
        ["git", "-c", "core.quotepath=false", "-c", "safe.directory=*", "-C", str(ROOT)] + args,
        capture_output=True,
        timeout=delai,
        env=env,
    )
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


from .agent import (  # noqa: F401  (déplacé dans agent.py : moteur ré-exporte ses noms)
    CAPABILITIES,
    WEB_TOOLS,
    PULLS,
    bench_client,
    local_engine,
    CALL_REMINDER,
    RE_TAG_CALL,
    RE_JSON_CALL,
    RE_MALFORMED_CALL,
    RE_XML_CALL,
    RE_CONTEXT,
    RE_MODEL_NAME,
    RE_CRASH,
    adjust_context,
    handover_document,
    proposed_title,
    overflows,
    with_keep_alive,
    plan_block,
    agent_loop,
    compute_speed,
    capabilities,
    ollama_path,
    compact_conversation,
    cancel_scribe,
    wait_scribe,
    start_scribe,
    prune,
    long_memory,
    side_model,
    answer_memory_choice,
    system_instructions,
    keep_alive_duration,
    write_model_registry,
    estimate,
    ollama_state,
    engine_state,
    current_engine,
    extract_text_calls,
    install_model,
    context_gauge,
    read_model_registry,
    fallback_model,
    known_models,
    ollama_json,
    forget_model,
    mode_tools,
    model_ps,
    restore_models,
    delete_model,
    turn,
)


def _free_other_engines(tout, sauf=None):
    """Arrête le serveur llama.cpp de Lutin s'il tourne (il redémarre tout seul au prochain message), et, si `tout`, le serveur compatible OpenAI que Lutin gère (ExLlamaV3, Colibri, LM Studio : à redémarrer à la main),
    sauf celui du moteur `sauf`. Rend les noms de ce qui a été libéré. Avant, « Libérer la VRAM » ne regardait qu'Ollama et répondait « aucun modèle en mémoire » avec un modèle llama.cpp de 22 Go chargé."""
    libres = []
    try:
        from . import llamacpp_engine as _ml, engines as _mo

        llama, proc = _mo.ENGINES.get("llamacpp"), _ml.SERVER.get("proc")
        if llama is not None and proc is not None and proc.poll() is None:
            llama.arreter()
            libres.append("llama.cpp")
        for gere in (
            [_mo.ENGINES.get(i) for i in _mo.MANAGED_SERVERS if i != sauf] if tout else []
        ):  # ExLlamaV3, LM Studio, Colibri : chacun son moteur (ADR 0020)
            if gere is not None and gere.arreter_gere():
                libres.append(gere.nom)
    except Exception as e:  # noqa: BLE001  (libérer est un confort : jamais une erreur de plus)
        log_event(f"Libération des autres moteurs impossible : {e!r}")
    return libres


def _ollama_listens():
    """Faux si Ollama est sur cette machine et que personne n'écoute sur son port, vu en 0,3 s au plus (sous Windows, une requête vers un port fermé attend ~2 s)."""
    partie = urllib.parse.urlsplit(OLLAMA)
    if partie.hostname not in ("127.0.0.1", "localhost", "::1"):
        return True
    try:
        with socket.create_connection((partie.hostname, partie.port or 11434), timeout=0.3):
            return True
    except OSError:
        return False


def kept_models(sauf=None):
    """Ce que les moteurs de Lutin gardent chargé sur cette machine, à afficher : les modèles d'Ollama, le llama-server de Lutin, et les serveurs ExLlamaV3, LM Studio ou Colibri
    qui tournent, sauf celui du moteur `sauf` (la demande en cours en a besoin, et il ne redémarre pas tout seul). Ce que `liberer_vram(tout=True, sauf=…)` rendrait."""
    noms = []
    if _ollama_listens():
        try:
            noms += [m.get("name") or m.get("model", "?") for m in ollama_json("/api/ps", None, 3).get("models", [])]
        except (urllib.error.URLError, OSError, ValueError):
            pass
    try:
        from . import llamacpp_engine as _ml, engines as _mo

        proc = _ml.SERVER.get("proc")
        if proc is not None and proc.poll() is None:
            noms.append("llama.cpp")
        for i in _mo.MANAGED_SERVERS:
            gere = _mo.ENGINES.get(i)
            if i != sauf and gere is not None and _ml.OpenAIEngine.actif(gere):
                noms.append(gere.nom)
    except Exception as e:  # noqa: BLE001  (une liste de confort : jamais une erreur de plus)
        log_event(f"Liste des modèles retenus impossible : {e!r}")
    return noms


def free_vram(tout=False, sauf=None):
    """Décharge les modèles chargés en mémoire : ceux d'Ollama, le serveur llama.cpp de Lutin, et — avec `tout` (le bouton « Libérer la VRAM ») — le serveur ExLlamaV3, Colibri ou LM Studio qu'il gère,
    sauf celui du moteur `sauf`."""
    autres = _free_other_engines(tout, sauf)
    try:
        charges = ollama_json("/api/ps", None, 3).get("models", [])
        ollama_ok = True
    except (urllib.error.URLError, OSError, ValueError):
        charges, ollama_ok = [], False
    if not charges:
        if autres:
            return {"ok": True, "message": _t("Déchargé(s) : {}").format(", ".join(autres))}
        return {
            "ok": True,
            "message": "Aucun modèle en mémoire, VRAM déjà libre."
            if ollama_ok
            else _t("Aucun modèle de Lutin en mémoire (Ollama n'est pas lancé), VRAM déjà libre."),
        }
    decharges = list(autres)
    for m in charges:
        nom = m.get("name") or m.get("model", "?")
        try:
            req = urllib.request.Request(
                OLLAMA + "/api/generate",
                data=json.dumps({"model": nom, "prompt": "x", "keep_alive": 0}).encode(),
                method="POST",
            )
            urllib.request.urlopen(req, timeout=60)
            decharges.append(nom)
        except (urllib.error.URLError, OSError) as e:
            decharges.append(_t("{} (échec : {})").format(nom, str(e)[:60]))
    return {"ok": True, "message": _t("Déchargé(s) : {}").format(", ".join(decharges))}


def start_ollama():
    exe = ollama_path()
    if not exe:
        raise ValueError("Ollama n'est pas installé : lance installer-assistant.bat.")
    if ollama_state()["actif"]:
        return "Ollama tourne déjà."
    if os.environ.get("LUTIN_DOCKER"):
        from . import docker_engines

        docker_engines.start_ollama(lambda: ollama_state()["actif"])
        return "Ollama démarré."
    env = dict(os.environ, **ENV_OLLAMA)
    from . import locations

    if locations.read_models_config() and not os.environ.get("OLLAMA_MODELS"):
        env["OLLAMA_MODELS"] = (
            locations.read_models_config()
        )  # le dossier choisi à l'installation, même si la variable de Windows n'est pas arrivée jusqu'ici
    elif not os.environ.get("OLLAMA_MODELS") and locations.seen_folder():
        env["OLLAMA_MODELS"] = (
            locations.seen_folder()
        )  # aucun réglage connu : le dernier dossier où Ollama avait des modèles (sinon il repart d'un dossier vide et tout semble perdu)
    # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP, surtout PAS DETACHED_PROCESS : sans console du tout, chaque programme à console qu'Ollama lance (le moteur de chaque modèle chargé)
    # ouvre sa propre fenêtre noire qui clignote. Avec une console cachée, ils la partagent et rien ne s'affiche.
    drapeaux = 0x08000000 | 0x00000200 if os.name == "nt" else 0
    subprocess.Popen(
        [exe, "serve"], env=env, creationflags=drapeaux, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    from . import local_ports

    for _ in range(30):
        time.sleep(0.5)
        local_ports.forget()  # il vient d'être lancé : un refus d'avant ne compte plus
        if ollama_state()["actif"]:
            return "Ollama démarré."
    raise ValueError("Ollama ne répond pas après 15 secondes.")


def stop_ollama():
    """Arrête Ollama (le service ou l'icône d'Ollama comprise), à la demande de l'utilisateur : nécessaire pour qu'il relise OLLAMA_MODELS. Renvoie True s'il ne répond plus ensuite."""
    if os.environ.get("LUTIN_DOCKER"):
        from . import docker_engines

        docker_engines.stop_ollama()
        return not ollama_state()["actif"]
    if os.name == "nt":
        for nom in ("ollama.exe", "ollama app.exe"):
            subprocess.run(["taskkill", "/F", "/IM", nom], capture_output=True, timeout=20)
    else:
        subprocess.run(["pkill", "-x", "ollama"], capture_output=True, timeout=20)
    for _ in range(20):
        time.sleep(0.5)
        if not ollama_state()["actif"]:
            return True
    return False


def restart_ollama():
    """Arrête puis relance Ollama avec le dossier de modèles choisi. Les modèles chargés en mémoire sont perdus (rechargés à la prochaine question)."""
    if ACTIVE_TURNS:
        raise ValueError(_t("Une réponse est en cours : attends sa fin avant de redémarrer Ollama."))
    if not stop_ollama():
        raise ValueError(
            _t(
                "Ollama ne s'arrête pas : quitte-le toi-même (icône en bas à droite) puis clique sur « Démarrer Ollama »."
            )
        )
    return start_ollama()


# --------------------------------------------------------------------------- serveur HTTP
from .icons import (  # noqa: F401  (moved to icons.py: core re-exports its names)
    ICONE_SVG,
    ICONS,
    icon_png,
)


CONCURRENT_TURNS = (
    2  # au plus deux réponses à la fois (une seule carte graphique : plus, ce serait lent et risqué pour la mémoire)
)
ACTIVE_TURNS = {}  # id de conversation -> threading.Event « stop » du tour en cours (une conversation = un tour à la fois)
TURNS_LOCK = threading.Lock()
TURNS_ROOT = {}  # id de conversation -> dossier de travail utilisé par sa réponse en cours (une seule racine à la fois, voir activer_travail)
BACKGROUND_TASKS = {}  # clé -> texte : ce que Lutin fait en arrière-plan (mise à jour d'une fiche…), montré dans la barre d'état de la page
TASKS_LOCK = threading.Lock()


class background_task:
    """`with tache_de_fond(cle, texte):` signale une tâche de fond pendant qu'elle dure (plusieurs en même temps possibles). Ne gêne jamais : la tâche se retire toujours, même sur erreur."""

    def __init__(self, cle, texte):
        self.cle, self.texte = cle, texte

    def __enter__(self):
        with TASKS_LOCK:
            BACKGROUND_TASKS[self.cle] = self.texte
        return self

    def __exit__(self, *_):
        with TASKS_LOCK:
            BACKGROUND_TASKS.pop(self.cle, None)
        return False


BENCH = {
    "en_cours": "",
    "etape": "",
    "erreur": "",
    "file": [],
}  # file : les modèles qui attendent leur tour dans une série (comparaison)


# --------------------------------------------------------------------------- dossiers de travail multiples
def config_path():
    c = os.environ.get("LUTIN_CONFIG")
    return Path(c) if c else None


def read_config():
    c = config_path()
    return _config.migrate_config(read_json(c, {})) if c else _config.migrate_config({})


def write_config(cfg):
    c = config_path()
    if not c:
        raise ValueError("Pas de fichier de configuration.")
    _config.save({"config": c.parent}, cfg)


def lutin_folders():
    """Les dossiers de Lutin lui-même : un dossier de travail ne peut ni les contenir ni être dedans."""
    c, cache = config_path(), os.environ.get("LUTIN_PROPOSITIONS")
    return [p for p in (c.parent if c else None, DATA, MEMORY, Path(cache).parent if cache else None) if p]


def set_root(chemin):
    """Change le dossier de travail courant. Appelé avec VERROU_TOURS tenu."""
    nouveau = Path(chemin).resolve()
    if nouveau != ROOT:
        _context.change(
            root=nouveau
        )  # not `global RACINE`: a write to the module's dictionary alone would leave the context behind
        PLAN["valide"] = False  # le plan du projet et l'index de rappel appartiennent à l'ancien dossier
        RECALL["signature"] = None


from .action_log import (  # noqa: F401  (moved to action_log.py: core re-exports its names)
    ACTION_LOG_MAX,
    LOGGED_TOOLS,
    log_path,
    record_action,
    read_log,
)


# --------------------------------------------------------------------------- banc d'essai des modèles (vitesse et notes mesurées)
def bench_path():
    return Path(os.environ.get("LUTIN_BENCH") or DATA / "bench.json")


def _measure_one(modele, rapide):
    """Mesure un modèle et enregistre le résultat. Ne lève jamais : une panne est notée dans BENCH['erreur']."""
    BENCH.update(en_cours=modele, etape="démarrage")
    try:
        from .hardware import detect

        mesure = _bench.run(
            bench_client(),
            modele,
            rapide,
            lambda nom, i, n: BENCH.update(etape=f"{nom} ({i + 1}/{n})"),
            detect().resume(),
            settings()["num_ctx"],
        )
        try:
            moteur = local_engine()
            mesure["moteur"] = {
                "id": moteur.id,
                "version": str(getattr(moteur, "version", lambda: "")() or "")[:40],
            }  # pour dire, plus tard, si une baisse vient d'un changement de moteur
        except Exception:  # noqa: BLE001
            pass
        _bench.save(bench_path(), mesure)
        if mesure.get("erreur"):
            BENCH["erreur"] = mesure["erreur"]
    except Exception as erreur:  # noqa: BLE001
        BENCH["erreur"] = str(erreur)[:200]
        log_event(f"Banc d'essai de {modele} : {erreur!r}")


def start_bench_series(modeles, rapide=False):
    """Mesure plusieurs modèles l'un après l'autre (la comparaison côte à côte). Un seul à la fois : deux mesures en même temps se fausseraient."""
    modeles = [m for m in dict.fromkeys(modeles) if m]
    if len(modeles) < 1:
        raise ValueError("Choisis au moins un modèle installé.")
    for m in modeles:
        if not RE_MODEL_NAME.match(m):
            raise ValueError("Nom de modèle invalide.")
    installes = set(local_engine().modeles()["installes"])  # ceux du moteur de cette machine, que le banc va mesurer
    absents = [m for m in modeles if m not in installes]
    if absents:
        raise ValueError("Ces modèles ne sont pas installés : " + ", ".join(absents))
    with TURNS_LOCK:
        if ACTIVE_TURNS:
            raise ValueError("Une réponse est en cours : le banc d'essai fausserait les mesures. Attends sa fin.")
        if BENCH["en_cours"]:
            raise ValueError("Un banc d'essai est déjà en cours ({}).".format(BENCH["en_cours"]))
        BENCH.update(en_cours=modeles[0], etape="démarrage", erreur="", file=modeles[1:])

    def travail():
        try:
            for i, m in enumerate(modeles):
                BENCH["file"] = modeles[i + 1 :]
                _measure_one(m, rapide)
        finally:
            BENCH.update(en_cours="", etape="", file=[])

    threading.Thread(target=travail, daemon=True, name="banc-serie").start()
    return {"ok": True, "modeles": modeles}


def stop_conversation(ident):
    """Bouton Arrêter : déclenche le stop du tour en cours (le modèle, les outils et les accords en attente s'arrêtent)."""
    with TURNS_LOCK:
        stop = ACTIVE_TURNS.get(ident)
    if stop is None:
        return {"ok": True, "actif": False}
    stop.set()
    threading.Thread(target=_hand_back, args=(ident, stop), daemon=True, name="arret-" + str(ident)).start()
    return {"ok": True, "actif": True}


ABANDON_TIMEOUT_S = (
    20  # un tour qui ne s'arrête pas 20 s après « Arrêter » est abandonné : l'utilisateur peut écrire de nouveau
)
TURN_LOCAL = threading.local()  # le « stop » du tour que ce fil exécute (pour ne rien enregistrer d'un tour abandonné)


def _hand_back(ident, stop):
    """Après « Arrêter », le tour s'arrête normalement en quelques secondes. S'il est figé (un outil qui ne répond plus, un modèle bloqué), on le retire de la liste des tours actifs : la page
    redevient utilisable sans redémarrer Lutin. Le tour abandonné n'écrira plus dans la conversation s'il finit un jour."""
    for _ in range(ABANDON_TIMEOUT_S * 2):
        time.sleep(0.5)
        with TURNS_LOCK:
            if ACTIVE_TURNS.get(ident) is not stop:
                return
    with TURNS_LOCK:
        if ACTIVE_TURNS.get(ident) is stop:
            stop.abandonne = True
            ACTIVE_TURNS.pop(ident, None)
            TURNS_ROOT.pop(ident, None)
            log_event(
                f"Tour abandonné {ABANDON_TIMEOUT_S} s après « Arrêter » (conversation {ident}) : la page est de nouveau utilisable."
            )


from .workspace_manager import (  # noqa: F401  (déplacé dans workspace_manager.py : moteur ré-exporte ses noms)
    activate_work,
    add_work,
    work_preview,
    change_work_path,
    choose_work,
    move_work,
    import_claude_project,
    list_folders,
    resume_detect,
    resume_import,
    remove_work,
    works_state,
)

from .server import (  # noqa: F401  (déplacé dans server.py : moteur ré-exporte ses noms)
    Handler,
)
from .ui_translation import (  # noqa: F401  (moved to ui_translation.py: core re-exports its names)
    UI_TEXT_KEYS,
    translate_json,
    translate_event,
)
from .startup_news import (  # noqa: F401  (moved to startup_news.py: core re-exports its names)
    new_lutin_version,
    read_proposals,
    handle_proposal,
)
from .serving import (  # noqa: F401  (moved to serving.py: core re-exports its names)
    local_ip,
    LOCAL_ADDRESSES,
    LutinServer,
    bind_port,
    also_listen_locally,
    write_console_file,
    LOGIN_PAGE_TEXTS,
    LOGIN_PAGE,
    main,
)


if __name__ == "__main__":
    main()
