"""The Lutin engine: a conversation agent (like Claude Code) plugged into a local model (Ollama).

It can list, read and search a work folder chosen by the user, write or edit a file (automatic backup + approval
asked, with the differences), run a command (approval asked, except plain reads), keep durable notes, and search the
web when the box is ticked. Durable context, like a CLAUDE.md: memoire/CONTEXTE.md (instructions, editable by hand) +
memoire/MEMOIRE.md (the assistant's notes). Conversations are kept in the data folder; when they get too long, the
model summarises the beginning.

Everything is local. Standard library only. The launcher (lutin.startup) sets the folders and the security level before
starting the server.

This module is also the hub: it re-exports the names of the modules extracted from it (tests reach them through `_m`),
and imports `server` at its end on purpose (cycle).
"""

import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import __version__ as _LUTIN_VERSION
from . import app_context as _context
from . import bench as _bench
from . import model_catalog
from . import config as _config
from . import failures as _failures
from . import auxiliary_models
from . import openai_endpoint as _openai_endpoint
from . import tool_settings
from .i18n import t as _t
from . import security as _sec
from .ollama_client import Ollama as _Ollama  # noqa: F401  (the bench client and the tests use it through this module)

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
# Read once from the environment by the application context (ADR 0014); these names read and write it (see
# _context.bind below).
_SETTINGS = _context.current().settings
# The work folder: the only part of the disk the assistant may read and modify.
ROOT = _SETTINGS.root
DATA = _SETTINGS.data
MEMORY = _SETTINGS.memory
OLLAMA = _SETTINGS.ollama_url
# Optional extension (image tool): without an address, its tools are not offered to the model.
TOOL_URL = _SETTINGS.tool_url
PORT = _SETTINGS.port
VERSION = _LUTIN_VERSION
# Written in the page: protects against requests coming from other sites.
TOKEN = secrets.token_hex(16)
# Written in a file reserved to the user: used by the command line (lutin chat), never in the page.
CONSOLE_TOKEN = secrets.token_hex(16)

# Security: the launcher replaces these values before starting the server (see lutin.security).
SECURITY = _sec.Security()
DEVICES = _sec.Devices()
# The switch and the tokens of the OpenAI-compatible endpoint (V2 API-006): the launcher gives them their file.
API_TOKENS = _openai_endpoint.Tokens()
PIN_LIMITER = _sec.RateLimiter(10, 60)
IP_LAN = ""
# function(scope) -> model proposals; provided by the launcher ("search" buttons of the Models tab).
MODEL_CHECKER = None

# Proposed models: the catalog shipped with Lutin (lutin/data/modeles.json), not code. The launcher may add a more
# recent copy.
_CATALOGUE = model_catalog.load(_SETTINGS.catalogue)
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
# num_thread / garde_min: machine load, i.e. processor cores used and minutes the model is kept in memory
# (None = automatic). rappels_auto: "scenario" (scriptwriter mode only), "toujours" or "jamais".
DEFAULT_SETTINGS = {
    "modele": _SETTINGS.default_model,
    "avance": False,
    "num_ctx": 24576,
    # The window follows the model in use (`fit_assistant.window_of`): False once the person typed theirs, None in the settings of
    # an older version, which did not say who chose.
    "fenetre_auto": None,
    # {"engine|model": tokens, as text}: the size accepted for one model alone, after a lack of memory or of room.
    "fenetres_par_modele": {},
    "temperature": None,  # None = the one the maker of the model advises (`model_advice`)
    "reflexion": False,
    "auto_ecriture": False,
    "auto_commandes": False,
    # The Docker workspace (V2 X-2): the image its container starts from (never pulled by Lutin) and whether the
    # container may use the network (never in strict offline mode).
    "docker_image": "python:3.12-slim",
    "docker_reseau": False,
    "mode": "polyvalent",
    "num_predict": 0,
    "tours_max": 14,
    "web": True,
    "top_p": None,
    "top_k": None,
    "min_p": None,
    # None = value recommended for the model family (see sampling_profile).
    "repeat_penalty": None,
    "garde_ressources": True,
    "seuil_ram_go": 3.0,
    "seuil_disque_go": 10.0,
    "plafond_donnees_go": 2.0,
    "limite_ram_commande_go": 0.0,
    # Bounds of the trash and of the snapshots (V2 SECURITY-004, EXECUTION-007): GB and days, snapped by clean_settings.
    "corbeille_go": 1.0,
    "corbeille_jours": 30,
    "instantane_max_go": 1.0,
    "instantanes_par_dossier": 20,
    "instantanes_total_go": 5.0,
    # Processes a command may run at once, its children included (V2 EXECUTION-005; 0: no limit).
    "limite_processus_commande": 512,
    # budget_go: the memory the machine's maintainer accepts to fill with a model (0 = computed from the machine).
    "budget_go": 0.0,
    # usage_pc: what the person does on the PC while the model runs ("" until they say); reserve_*_go: what they want
    # left free (None = decided by the use), see fit_assistant.
    "usage_pc": "",
    "reserve_vram_go": None,
    "reserve_ram_go": None,
    "reserve_disque_go": None,
    "liberer_si_comfy": True,
    "rappels_auto": "scenario",
    "num_thread": None,
    "garde_min": None,
    "essai_a_blanc": False,
    "copie_conversations": False,
    "conseil_machine": True,
    "routage": False,
    # Where answers come from (answer_place.py): local_only, prefer_local, prefer_online or online_only; and the online model
    # they start with, as "engine|model" ("": the one in the middle by price).
    "lieu_reponses": "prefer_local",
    "modele_en_ligne": "",
    # When to offer an online model under an answer of this machine (online_advice.py): off, economy, balanced or quality.
    "conseil_en_ligne": "balanced",
    # The local model rereads its answer to a hard request, to offer an online one when it doubts (agent/self_check.py).
    "relecture_reponse": False,
    "cluster": None,
    "moteur": "ollama",
    # The fallback chain (RUNTIME-012): "engine:model" in order, tried when the engine stays out of reach. Empty: none.
    "repli_fournisseurs": [],
    "machine": "",
    "modeles_par_moteur": {},
    "modele_annexe": "",
    # An auxiliary model per function (PROVIDER-003): {function: model or "engine:model"}. Empty: the general one above, then
    # the main model.
    "modeles_annexes": {},
    "reflexion_tours": "toujours",
    "memoire_longue": "fichier",
    "fiche_part": 10,
    "fiche_scribe": True,
    "recherche_sens": False,
    # The files of the project's folder in the recall (2.2, ADR 0036): off until the measure of the map says « keep ».
    "index_fichiers_projet": False,
    # the map of each project (ADR 0038): {project: "on" | "paused"}, absent is off
    "carte_projets": {},
    "modele_embeddings": "nomic-embed-text",
    # The traces of the conversations in the store (ADR 0027, item 5): "metadonnees" (never the text), "contenu"
    # (secrets removed, kept traces_jours days), "aucune".
    "traces": "metadonnees",
    "traces_jours": 30,
    # The export of the traces in the OTLP format (ADR 0027 item 7, OBS-006): off, to an address the person types, this
    # machine only unless a remote one is allowed, never the text of the messages unless they say so, never in strict
    # offline mode (otlp_export.py).
    # Team mode (ADR 0028, RUNTIME-016): off. Turned on by whoever configures Lutin, after reading the plan card.
    "mode_equipe": False,
    "export_otlp": False,
    "otlp_adresse": "",
    "otlp_distant": False,
    "otlp_contenu": False,
    # Run the data migrations that wait at start, without asking (a start without a screen: Docker).
    "migration_auto": False,
    # Undo a turn (ADR 0030): how many of the last turns of a conversation stay undoable, and the size of a file over
    # which its « before » is not kept (said before the write is approved).
    "annulation_tours": 10,
    "annulation_fichier_max_mo": 50,
    # A request starts with a plan step the person approves (ADR 0032); each conversation can change it.
    "plan_dabord": False,
    # Grammar-constrained tool calls on llama.cpp (PROVIDER-007): experimental, off by default.
    "outils_grammaire": False,
    # The no-progress guard (RUNTIME-008): « strict », « normal » or « souple » (loop_detection.SENSITIVITY).
    "garde_boucles": "normal",
    # The kinds of learning written without a validation (ADR 0024): none by default; « fact », « preference »,
    # « decision », « lesson » may be chosen. Never a skill.
    "apprentissage_auto": [],
    # the skills the model may not change, even with an approval (A-2): « skills/name.md », « .claude/skills/… »
    "competences_verrouillees": [],
    # the curator (A-3): off by default; it proposes to archive a skill neither read nor changed for this many days
    "curateur": False,
    "curateur_jours": 90,
}
# The re-exporting imports below are not at the top on purpose (E402): see the note before `_hardware` further down.
from .settings_bounds import (  # noqa: F401, E402  (moved to settings_bounds.py: core re-exports its names)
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


DEFAULT_SETTINGS.update(tool_settings.DEFAULTS)


ENV_OLLAMA = {"OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0", "OLLAMA_KEEP_ALIVE": "5m"}
MAX_TURNS = 14
# Answers in a row without an update before the task list is closed (the model moved on to something else).
MAX_TASK_AGE = 3
# Off in the tests (they must not depend on the real state of the machine).
RESOURCE_GUARD = _SETTINGS.resource_guard
# Starts Ollama by itself when it is stopped at the time of a request (off in the tests).
AUTO_START = _SETTINGS.auto_start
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


# The allow-list of reads is built by command_safety from the commands below (ADR 0033); re-exported for the tests.
from .command_safety import build_read_commands  # noqa: F401, E402

# The commands the user declared safe (Settings > Tools), set by tool_settings.apply.
COMMANDS_WITHOUT_APPROVAL = ()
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
# Lutin's own; Settings > Tools may add more (see tool_settings).
BASE_IGNORED_FOLDERS = frozenset(IGNORED_FOLDERS)
# Maximum time of a command of the "executer" tool (adjustable: Settings > Tools).
COMMAND_TIMEOUT_S = 240
# Precise paths to skip (in addition to the names of IGNORED_FOLDERS).
IGNORED_PATHS = ()
# At most this many seconds for a search (big folder on the network).
SEARCH_TIMEOUT = 25
LOG_MAX = 1_000_000


class ToolError(Exception):
    """An error the model must see and fix (path refused, missing file...).

    `category` is its class in the failure taxonomy (`failures`, RUNTIME-011): `tool` unless the raiser says better
    (`security` for a path outside the project, `validation` for a badly formed call...)."""

    def __init__(self, *args, category=""):
        super().__init__(*args)
        self.category = category or _failures.TOOL


class TurnStopped(Exception):
    """The user pressed Stop (or closed the page): the turn ends there."""


def log_event(text):
    """Write to donnees/lutin.log (Ollama and tool errors...) so problems can be diagnosed afterwards. Never raises.

    A secret in the text is replaced by its kind (SECURITY-008): an error can quote a key or an address with a password."""
    from . import secret_detector

    try:
        text = secret_detector.redact(str(text))
        f = DATA / "lutin.log"
        f.parent.mkdir(parents=True, exist_ok=True)
        if f.is_file() and f.stat().st_size > LOG_MAX:
            os.replace(str(f), str(f.with_name("lutin.log.1")))
        with open(f, "a", encoding="utf-8") as fh:
            fh.write("{} {}\n".format(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), " ".join(str(text).split())[:1200]))
    except OSError:
        pass


def path_ignored(p):
    """True if p (in the project) is a technical folder to skip (names ignored everywhere, or precise paths)."""
    try:
        r = Path(p).resolve().relative_to(_context.root())  # the turn's folder (F-3a)
    except ValueError:
        # A link leaving the project: not handled here (safe_path will refuse it at read time).
        return True
    if any(part in IGNORED_FOLDERS for part in r.parts):
        return True
    posix = r.as_posix().lower()
    return any(posix == c or posix.startswith(c + "/") for c in IGNORED_PATHS)


from .storage import (  # noqa: F401, E402  (moved to storage.py: core re-exports its names)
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
    read_temperature,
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
    """The settings in force (defaults of new conversations, and machine settings).

    The options specific to each conversation are separate: see storage.options_read.
    """
    r = dict(DEFAULT_SETTINGS)
    raw = read_json(DATA / "reglages.json", {})
    r.update({k: v for k, v in raw.items() if k in DEFAULT_SETTINGS})
    # ExLlamaV3, LM Studio or Colibri chosen inside the settings of the "openai" engine before ADR 0020: read as that
    # engine, the file is not rewritten.
    if r.get("moteur") == "openai":
        from . import engines, llamacpp_engine

        r["moteur"] = engines.chosen_id(r["moteur"], llamacpp_engine.old_server())
    # The follow-up sheet for everyone (ADR 0019): an old stored "resume" or "demander" counts as the sheet, the file is
    # not rewritten.
    r["memoire_longue"] = "fichier"
    r["num_ctx"] = max(4096, min(131072, int(r["num_ctx"])))
    if not isinstance(r["fenetre_auto"], bool):
        r["fenetre_auto"] = True if r["num_ctx"] == DEFAULT_SETTINGS["num_ctx"] else None
    r["temperature"] = read_temperature(r["temperature"])
    r["num_predict"] = max(0, min(32768, int(r.get("num_predict", 0))))
    r["tours_max"] = max(4, min(40, int(r.get("tours_max", 14))))
    r["avance"] = bool(r.get("avance"))
    r["essai_a_blanc"] = bool(r.get("essai_a_blanc"))
    r["fiche_scribe"] = bool(r.get("fiche_scribe", True))
    r["recherche_sens"] = bool(r.get("recherche_sens"))
    r["index_fichiers_projet"] = bool(r.get("index_fichiers_projet"))
    from . import map_jobs

    r["carte_projets"] = map_jobs.clean_states(r.get("carte_projets"))
    if r.get("traces") not in ("metadonnees", "contenu", "aucune"):
        r["traces"] = "metadonnees"
    try:
        r["traces_jours"] = max(1, min(365, int(r.get("traces_jours", 30))))
    except (TypeError, ValueError):
        r["traces_jours"] = 30
    r["mode_equipe"] = bool(r.get("mode_equipe"))
    r["export_otlp"] = bool(r.get("export_otlp"))
    r["otlp_distant"] = bool(r.get("otlp_distant"))
    r["otlp_contenu"] = bool(r.get("otlp_contenu"))
    r["otlp_adresse"] = str(r.get("otlp_adresse") or "").strip()[:300]
    r["migration_auto"] = bool(r.get("migration_auto"))
    r["plan_dabord"] = bool(r.get("plan_dabord"))
    r["outils_grammaire"] = bool(r.get("outils_grammaire"))
    if r.get("garde_boucles") not in ("strict", "normal", "souple"):
        r["garde_boucles"] = "normal"
    locked = r.get("competences_verrouillees")
    r["competences_verrouillees"] = (
        [item for item in locked if isinstance(item, str) and item] if isinstance(locked, list) else []
    )
    r["modeles_annexes"] = auxiliary_models.clean(r.get("modeles_annexes"))
    chain = r.get("repli_fournisseurs")
    # at most eight entries, each "engine:model" (what is not is told and skipped when the chain is used)
    r["repli_fournisseurs"] = (
        [item.strip()[:200] for item in chain if isinstance(item, str) and item.strip()][:8]
        if isinstance(chain, list)
        else []
    )
    chosen = r.get("apprentissage_auto")
    r["apprentissage_auto"] = (
        [kind for kind in ("fact", "preference", "decision", "lesson") if kind in chosen]
        if isinstance(chosen, list)
        else []
    )
    for key, low, high, default in (
        ("annulation_tours", 1, 50, 10),
        ("annulation_fichier_max_mo", 1, 2000, 50),
        ("limite_processus_commande", 0, 100_000, 512),
        ("corbeille_jours", 1, 3650, 30),
        ("instantanes_par_dossier", 1, 200, 20),
    ):
        try:
            r[key] = max(low, min(high, int(r.get(key, default))))
        except (TypeError, ValueError):
            r[key] = default
    for key, low, high, default in (
        ("corbeille_go", 0.01, 100.0, 1.0),
        ("instantane_max_go", 0.01, 50.0, 1.0),
        ("instantanes_total_go", 0.05, 500.0, 5.0),
    ):
        try:
            value = float(r.get(key, default))
            r[key] = max(low, min(high, value)) if value == value else default
        except (TypeError, ValueError):
            r[key] = default
    if not re.match(r"^[A-Za-z0-9_./:-]{1,100}$", str(r.get("modele_embeddings") or "")):
        r["modele_embeddings"] = "nomic-embed-text"
    try:
        # Share of the context window the follow-up sheet may take (in %).
        r["fiche_part"] = max(5, min(25, int(r.get("fiche_part", 10))))
    except (TypeError, ValueError):
        r["fiche_part"] = 10
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._/:@-]{0,199}$", str(r.get("docker_image") or "")):
        r["docker_image"] = DEFAULT_SETTINGS["docker_image"]
    r["docker_reseau"] = bool(r.get("docker_reseau"))
    tool_settings.clean(r)
    # The tool limits follow the settings (nothing is redone as long as they do not change).
    tool_settings.apply(r, sys.modules[__name__])
    return clean_resources(clean_sampling(r))


# Not at the top on purpose (E402): core and the modules extracted from it import each other, so each import comes
# after the names the imported module reads from core.
from . import hardware as _hardware  # noqa: E402

# The memory the user wants for the models (see Profil.budget_go).
_hardware.USER_BUDGET = lambda: settings().get("budget_go") or ""


from .tools import (  # noqa: F401, E402  (moved to tools.py: core re-exports its names)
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
    counted_difference,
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


from .web import (  # noqa: F401, E402  (moved to web.py: core re-exports its names)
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


from .project_map import (  # noqa: F401, E402  (moved to project_map.py: core re-exports its names)
    PLAN,
    PLAN_CACHE,
    PLAN_TIMEOUT,
    PLAN_EXT,
    PLAN_MAX,
    RE_SYM_JS,
    RE_SYM_PY,
    build_plan,
    refresh_plan,
    conversation_sections,
    file_summary,
    plan_text,
)


from .recall import (  # noqa: F401, E402  (moved to recall.py: core re-exports its names)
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


from .health import (  # noqa: F401, E402  (moved to health.py: core re-exports its names)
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
    """Is ComfyUI running, and is it generating? (it shares the graphics card with the language model)"""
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
    """Total and free space of the disks holding the Ollama models, the project and the assistant's data."""
    if os.environ.get("LUTIN_DEMO"):
        disk = {"total": 931 * 10**9, "libre": 412 * 10**9, "racine": "C:\\"}
        return {"Ollama (modèles)": disk, "Projet": disk, "Données de l'assistant": disk}
    return {
        "Ollama (modèles)": disk_space(ollama_models_folder()),
        "Projet": disk_space(_context.root()),
        "Données de l'assistant": disk_space(DATA),
    }


def system_measures():
    """All the raw measures at once (kept apart from their interpretation, so that it can be tested).

    The slow measures (graphics card, ComfyUI, disks) run in parallel and are kept a few seconds (health.memo); the
    size of the data folder is redone in the background.
    """
    with ThreadPoolExecutor(max_workers=4) as pool:
        vram, comfy, disks = (
            pool.submit(memo, "vram", video_memory),
            pool.submit(memo, "comfy", comfy_state),
            pool.submit(memo, "disques", measure_disks),
        )
        # The very first measure of a big folder (or of a network share) may take seconds: in parallel with the others.
        size = pool.submit(folder_size, DATA)
        ram = system_memory()
        return {
            "ram": ram,
            "vram": vram.result(),
            "comfy": comfy.result(),
            "disques": disks.result(),
            "donnees_octets": size.result(),
        }


from .change_review import (  # noqa: F401, E402  (moved to change_review.py: core re-exports its names)
    GIT_STATES,
    _call_tool,
    undo_turn,
    call_tool,
    git_paths,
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


def git(args, timeout=60):
    """Run git in the project. Returns (code, output, error).

    Through `git_safe.run`: git keeps its check of who owns the folder (on a network share it may refuse: the Git screen
    says how to trust the folder), a minimal environment, and no hook, fsmonitor program or filter driver of the
    repository. Nothing is written to the git configuration.
    """
    from . import git_safe

    r = git_safe.run(args, _context.root(), DATA / "git-no-hooks", timeout, options=("core.quotepath=false",))
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


from .agent import (  # noqa: F401, E402  (moved to agent.py: core re-exports its names)
    CAPABILITIES,
    WEB_TOOLS,
    PULLS,
    bench_client,
    local_engine,
    CALL_REMINDER,
    RE_MALFORMED_CALL,
    RE_CONTEXT,
    RE_MODEL_NAME,
    RE_CRASH,
    adjust_context,
    handover_document,
    proposed_title,
    translate_text,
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
    stop_or_forget_download,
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


# --------------------------------------------------------------------------- HTTP server
from .icons import (  # noqa: F401, E402  (moved to icons.py: core re-exports its names)
    ICONE_SVG,
    ICONS,
    icon_png,
)


# At most two answers at a time (a single graphics card: more would be slow and risky for memory).
CONCURRENT_TURNS = 2
# The running turns are the context's (ADR 0014 stage 2, `app_context.Turns`); these names read it (bind below).
_TURNS = _context.current().turns
# Conversation id -> "stop" threading.Event of the running turn (one conversation = one turn at a time).
ACTIVE_TURNS = _TURNS.active
TURNS_LOCK = _TURNS.lock
# Conversation id -> work folder used by its running answer (each turn has its own, see turn_runner.reserve).
TURNS_ROOT = _TURNS.roots
# key -> text: what Lutin does in the background (updating a sheet...), shown in the status bar of the page.
BACKGROUND_TASKS = _TURNS.background
TASKS_LOCK = _TURNS.background_lock
# Conversation id -> the messages waiting for its running turn to end, in order (V2 F-9, turn_runner.enqueue).
TURN_QUEUES = _TURNS.queues
# The events of the conversations, with their seq, to catch up (V2 F-6, events.Log); the store continues the seq and
# keeps the traces (traces.py), once migration M-2 is done.
EVENT_LOG = _TURNS.events


def _plug_traces():
    from . import traces

    EVENT_LOG.attach(first_seq=traces.first_seq, sink=traces.record)


_plug_traces()
_context.bind(
    __name__,
    {
        "ACTIVE_TURNS": "active",
        "TURNS_LOCK": "lock",
        "TURNS_ROOT": "roots",
        "BACKGROUND_TASKS": "background",
        "TASKS_LOCK": "background_lock",
        "TURN_QUEUES": "queues",
        "EVENT_LOG": "events",
    },
    part="turns",
)


class background_task:
    """`with background_task(cle, texte):` reports a background task while it lasts (several at once are possible).

    Never gets in the way: the task is always removed, even on error.
    """

    def __init__(self, cle, text):
        self.cle, self.texte = cle, text

    def __enter__(self):
        with TASKS_LOCK:
            BACKGROUND_TASKS[self.cle] = self.texte
        return self

    def __exit__(self, *_):
        with TASKS_LOCK:
            BACKGROUND_TASKS.pop(self.cle, None)
        return False


# "file": the models waiting for their turn in a series (comparison).
BENCH = {
    "en_cours": "",
    "etape": "",
    "erreur": "",
    "file": [],
}


# --------------------------------------------------------------------------- multiple work folders
def config_path():
    """Path of the configuration file (LUTIN_CONFIG), or None when there is none."""
    c = os.environ.get("LUTIN_CONFIG")
    return Path(c) if c else None


def read_config():
    """The migrated configuration (an empty one when there is no file)."""
    c = config_path()
    return _config.migrate_config(read_json(c, {})) if c else _config.migrate_config({})


def write_config(cfg):
    """Save the configuration; raises ValueError when there is no configuration file."""
    c = config_path()
    if not c:
        raise ValueError(_t("Pas de fichier de configuration."))
    _config.save({"config": c.parent}, cfg)


def lutin_folders():
    """Lutin's own folders: a work folder can neither contain them nor be inside them."""
    c, cache = config_path(), os.environ.get("LUTIN_PROPOSITIONS")
    return [p for p in (c.parent if c else None, DATA, MEMORY, Path(cache).parent if cache else None) if p]


def set_root(path):
    """Change the process's work folder (the one the page shows; a running turn keeps its own). Called with TURNS_LOCK held."""
    new_root = Path(path).resolve()
    if new_root != ROOT:
        # Not `global ROOT`: a write to the module's dictionary alone would leave the context behind.
        _context.change(root=new_root)
        # The project plan and the recall index belong to the old folder.
        PLAN["valide"] = False
        RECALL["signature"] = None


from .action_log import (  # noqa: F401, E402  (moved to action_log.py: core re-exports its names)
    ACTION_LOG_MAX,
    LOGGED_TOOLS,
    log_path,
    record_action,
    read_log,
)


# --------------------------------------------------------------------------- model benchmark (speed and measured scores)
def bench_path():
    """Path of the benchmark results file."""
    return Path(os.environ.get("LUTIN_BENCH") or DATA / "bench.json")


def _measure_one(model, quick):
    """Measure one model and record the result. Never raises: a failure is noted in BENCH['erreur']."""
    BENCH.update(en_cours=model, etape="démarrage")
    try:
        from .hardware import detect

        measurement = _bench.run(
            bench_client(),
            model,
            quick,
            lambda name, i, n: BENCH.update(etape=f"{name} ({i + 1}/{n})"),
            detect().resume(),
            settings()["num_ctx"],
        )
        try:
            engine = local_engine()
            # To tell, later, whether a drop comes from an engine change.
            measurement["moteur"] = {
                "id": engine.id,
                "version": str(getattr(engine, "version", lambda: "")() or "")[:40],
            }
        except Exception:  # noqa: BLE001
            pass
        _bench.save(bench_path(), measurement)
        if measurement.get("erreur"):
            BENCH["erreur"] = measurement["erreur"]
    except Exception as error:  # noqa: BLE001
        BENCH["erreur"] = str(error)[:200]
        log_event(f"Banc d'essai de {model} : {error!r}")


def start_bench_series(modeles, rapide=False):
    """Measure several models one after the other (the side-by-side comparison).

    One at a time: two measures at once would skew each other.
    """
    modeles = [m for m in dict.fromkeys(modeles) if m]
    if len(modeles) < 1:
        raise ValueError(_t("Choisis au moins un modèle installé."))
    for m in modeles:
        if not RE_MODEL_NAME.match(m):
            raise ValueError(_t("Nom de modèle invalide."))
    # Those of this machine's engine, which the benchmark will measure.
    installed = set(local_engine().models()["installes"])
    missing = [m for m in modeles if m not in installed]
    if missing:
        raise ValueError(_t("Ces modèles ne sont pas installés : {}").format(", ".join(missing)))
    with TURNS_LOCK:
        if ACTIVE_TURNS:
            raise ValueError(_t("Une réponse est en cours : le banc d'essai fausserait les mesures. Attends sa fin."))
        if BENCH["en_cours"]:
            raise ValueError(_t("Un banc d'essai est déjà en cours ({}).").format(BENCH["en_cours"]))
        BENCH.update(en_cours=modeles[0], etape="démarrage", erreur="", file=modeles[1:])

    def run_series():
        try:
            for i, m in enumerate(modeles):
                BENCH["file"] = modeles[i + 1 :]
                _measure_one(m, rapide)
        finally:
            BENCH.update(en_cours="", etape="", file=[])

    threading.Thread(target=run_series, daemon=True, name="banc-serie").start()
    return {"ok": True, "modeles": modeles}


def stop_conversation(ident):
    """Stop button: trigger the stop of the running turn (the model, the tools and pending approvals all stop).

    The messages waiting for this conversation (V2 F-9) are taken out of the queue: « Stop » means stop."""
    from . import turn_runner

    turn_runner.cancel_queued(ident)
    with TURNS_LOCK:
        stop = ACTIVE_TURNS.get(ident)
    if stop is None:
        return {"ok": True, "actif": False}
    stop.set()
    threading.Thread(target=_hand_back, args=(ident, stop), daemon=True, name="arret-" + str(ident)).start()
    return {"ok": True, "actif": True}


# A turn that does not stop 20 s after "Stop" is abandoned: the user can write again.
ABANDON_TIMEOUT_S = 20
# The "stop" of the turn this thread runs (so that nothing is recorded from an abandoned turn).
TURN_LOCAL = threading.local()


def _hand_back(ident, stop):
    """After "Stop", the turn normally ends in a few seconds.

    If it is stuck (a tool that no longer answers, a blocked model), remove it from the list of active turns: the page
    becomes usable again without restarting Lutin. The abandoned turn will no longer write to the conversation if it
    ever finishes.
    """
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


from .workspace_manager import (  # noqa: F401, E402  (moved to workspace_manager.py: core re-exports its names)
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

from .server import (  # noqa: F401, E402  (moved to server.py: core re-exports its names)
    Handler,
)
from .engine_memory import (  # noqa: F401, E402  (moved to engine_memory.py: core re-exports its names)
    _free_other_engines,
    _ollama_listens,
    free_vram,
    kept_models,
)
from .ollama_process import (  # noqa: F401, E402  (moved to ollama_process.py: core re-exports its names)
    restart_ollama,
    start_ollama,
    stop_ollama,
)
from .ui_translation import (  # noqa: F401, E402  (moved to ui_translation.py: core re-exports its names)
    UI_TEXT_KEYS,
    translate_json,
    translate_event,
)
from .startup_news import (  # noqa: F401, E402  (moved to startup_news.py: core re-exports its names)
    new_lutin_version,
    read_proposals,
    handle_proposal,
)
from .serving import (  # noqa: F401, E402  (moved to serving.py: core re-exports its names)
    local_ip,
    LOCAL_ADDRESSES,
    LutinServer,
    bind_port,
    also_listen_locally,
    write_console_file,
    main,
)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, BENCH, ENV_OLLAMA, initial=True)


if __name__ == "__main__":
    main()
