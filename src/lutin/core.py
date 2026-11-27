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

from . import __version__ as _LUTIN_VERSION
from . import app_context as _context
from . import bench as _bench
from . import model_catalog
from . import config as _config
from . import tool_settings
from . import security as _sec
from .i18n import t as _t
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
    # None = value recommended for the model family (see sampling_profile).
    "repeat_penalty": None,
    "garde_ressources": True,
    "seuil_ram_go": 3.0,
    "seuil_disque_go": 10.0,
    "plafond_donnees_go": 2.0,
    "limite_ram_commande_go": 0.0,
    # budget_go: the memory the machine's maintainer accepts to fill with a model (0 = computed from the machine).
    "budget_go": 0.0,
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


def build_read_commands(posix, en_plus=()):
    """The plain reads run without approval: read-only git, echo, and the system read commands.

    Those are dir / type / where on Windows; ls / cat / pwd / which elsewhere. `en_plus`: safe commands added by the
    user (Settings > Tools), already validated: the exact command, or followed by arguments without chaining.
    """
    # An argument: no chaining, no redirection, no substitution, no line break (for sh, a second command).
    argument = r"[^|&;<>`$\x00-\x08\x0a-\x1f]"
    common = r"git (status|diff|log|show|branch|ls-files)\b" + argument + r"*|python -V|echo " + argument + "*"
    system_commands = (
        (r"ls\b" + argument + r"*|cat " + argument + r"+|pwd|which " + argument + "+")
        if posix
        else (r"dir\b" + argument + r"*|type " + argument + r"+|where " + argument + "+")
    )
    custom = "".join("|" + re.escape(c) + r"(?: " + argument + "+)?" for c in en_plus)
    # \Z and not $: "$" accepts a trailing line break.
    return re.compile("^(" + common + "|" + system_commands + custom + r")\Z", re.I)


# This allow-list is only a first filter: what passes it is then re-read argument by argument and run WITHOUT a shell
# (see lutin.safe_commands, tools.plan_lecture).
READ_COMMANDS = build_read_commands(os.name != "nt")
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
    """An error the model must see and fix (path refused, missing file...)."""


class TurnStopped(Exception):
    """The user pressed Stop (or closed the page): the turn ends there."""


def log_event(texte):
    """Write to donnees/lutin.log (Ollama and tool errors...) so problems can be diagnosed afterwards. Never raises."""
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
    """True if p (in the project) is a technical folder to skip (names ignored everywhere, or precise paths)."""
    try:
        r = Path(p).resolve().relative_to(ROOT)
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
        # Share of the context window the follow-up sheet may take (in %).
        r["fiche_part"] = max(5, min(25, int(r.get("fiche_part", 10))))
    except (TypeError, ValueError):
        r["fiche_part"] = 10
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
        "Projet": disk_space(ROOT),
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
    """Run git in the project. Returns (code, output, error).

    "-c safe.directory=*": on a network share (NAS), git otherwise refuses the folder ("dubious ownership"). The setting
    only applies to this call, nothing is written to the git configuration.
    """
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    r = subprocess.run(
        ["git", "-c", "core.quotepath=false", "-c", "safe.directory=*", "-C", str(ROOT), *args],
        capture_output=True,
        timeout=delai,
        env=env,
    )
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


from .agent import (  # noqa: F401, E402  (moved to agent.py: core re-exports its names)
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


def _free_other_engines(all_engines, except_engine=None):
    """Stop Lutin's llama.cpp server if it runs (it restarts by itself at the next message).

    With `all_engines`, also stop the OpenAI-compatible server Lutin manages (ExLlamaV3, Colibri, LM Studio: to restart
    by hand), except the one of the engine `except_engine`. Returns the names of what was freed. Before, "Free the
    VRAM" only looked at Ollama and answered "no model in memory" with a 22 GB llama.cpp model loaded.
    """
    freed = []
    try:
        from . import engines, llamacpp_engine

        llama, proc = engines.ENGINES.get("llamacpp"), llamacpp_engine.SERVER.get("proc")
        if llama is not None and proc is not None and proc.poll() is None:
            llama.arreter()
            freed.append("llama.cpp")
        # ExLlamaV3, LM Studio, Colibri: each has its own engine (ADR 0020).
        managed_ids = [i for i in engines.MANAGED_SERVERS if i != except_engine] if all_engines else []
        for managed in [engines.ENGINES.get(i) for i in managed_ids]:
            # A loop, not a comprehension: what was already stopped stays reported if a later stop raises.
            if managed is not None and managed.arreter_gere():
                freed.append(managed.nom)  # noqa: PERF401
    # Freeing is a convenience: never one more error.
    except Exception as e:  # noqa: BLE001
        log_event(f"Libération des autres moteurs impossible : {e!r}")
    return freed


def _ollama_listens():
    """False if Ollama is on this machine and nobody listens on its port, seen in 0.3 s at most.

    (On Windows, a request to a closed port waits about 2 s.)
    """
    url_parts = urllib.parse.urlsplit(OLLAMA)
    if url_parts.hostname not in ("127.0.0.1", "localhost", "::1"):
        return True
    try:
        with socket.create_connection((url_parts.hostname, url_parts.port or 11434), timeout=0.3):
            return True
    except OSError:
        return False


def kept_models(sauf=None):
    """What Lutin's engines keep loaded on this machine, for display.

    The Ollama models, Lutin's llama-server, and the ExLlamaV3, LM Studio or Colibri servers that run, except the one of
    the engine `sauf` (the current request needs it, and it does not restart by itself). What
    `free_vram(tout=True, sauf=...)` would free.
    """
    names = []
    if _ollama_listens():
        try:
            names += [m.get("name") or m.get("model", "?") for m in ollama_json("/api/ps", None, 3).get("models", [])]
        except (urllib.error.URLError, OSError, ValueError):
            pass
    try:
        from . import engines, llamacpp_engine

        proc = llamacpp_engine.SERVER.get("proc")
        if proc is not None and proc.poll() is None:
            names.append("llama.cpp")
        for i in engines.MANAGED_SERVERS:
            managed = engines.ENGINES.get(i)
            if i != sauf and managed is not None and llamacpp_engine.OpenAIEngine.actif(managed):
                names.append(managed.nom)
    # A convenience list: never one more error.
    except Exception as e:  # noqa: BLE001
        log_event(f"Liste des modèles retenus impossible : {e!r}")
    return names


def free_vram(tout=False, sauf=None):
    """Unload the models loaded in memory: Ollama's, Lutin's llama.cpp server.

    With `tout` (the "Free the VRAM" button), also the ExLlamaV3, Colibri or LM Studio server it manages, except the one
    of the engine `sauf`.
    """
    others = _free_other_engines(tout, sauf)
    try:
        loaded = ollama_json("/api/ps", None, 3).get("models", [])
        ollama_ok = True
    except (urllib.error.URLError, OSError, ValueError):
        loaded, ollama_ok = [], False
    if not loaded:
        if others:
            return {"ok": True, "message": _t("Déchargé(s) : {}").format(", ".join(others))}
        return {
            "ok": True,
            "message": "Aucun modèle en mémoire, VRAM déjà libre."
            if ollama_ok
            else _t("Aucun modèle de Lutin en mémoire (Ollama n'est pas lancé), VRAM déjà libre."),
        }
    unloaded = list(others)
    for m in loaded:
        name = m.get("name") or m.get("model", "?")
        try:
            req = urllib.request.Request(
                OLLAMA + "/api/generate",
                data=json.dumps({"model": name, "prompt": "x", "keep_alive": 0}).encode(),
                method="POST",
            )
            urllib.request.urlopen(req, timeout=60)
            unloaded.append(name)
        except (urllib.error.URLError, OSError) as e:
            unloaded.append(_t("{} (échec : {})").format(name, str(e)[:60]))
    return {"ok": True, "message": _t("Déchargé(s) : {}").format(", ".join(unloaded))}


def start_ollama():
    """Start Ollama and wait up to 15 seconds for it to answer. Raises ValueError when it is missing or silent."""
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
        # The folder chosen at install time, even if the Windows variable did not reach this process.
        env["OLLAMA_MODELS"] = locations.read_models_config()
    elif not os.environ.get("OLLAMA_MODELS") and locations.seen_folder():
        # No known setting: the last folder where Ollama had models (otherwise it starts from an empty folder and
        # everything looks lost).
        env["OLLAMA_MODELS"] = locations.seen_folder()
    # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP, above all NOT DETACHED_PROCESS: with no console at all, every console
    # program Ollama starts (the engine of each loaded model) opens its own flashing black window. With a hidden
    # console they share it and nothing shows.
    flags = 0x08000000 | 0x00000200 if os.name == "nt" else 0
    subprocess.Popen([exe, "serve"], env=env, creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    from . import local_ports

    for _ in range(30):
        time.sleep(0.5)
        # It was just started: an earlier refusal no longer counts.
        local_ports.forget()
        if ollama_state()["actif"]:
            return "Ollama démarré."
    raise ValueError("Ollama ne répond pas après 15 secondes.")


def stop_ollama():
    """Stop Ollama (its service and tray icon included) at the user's request: needed so it re-reads OLLAMA_MODELS.

    Returns True if it no longer answers afterwards.
    """
    if os.environ.get("LUTIN_DOCKER"):
        from . import docker_engines

        docker_engines.stop_ollama()
        return not ollama_state()["actif"]
    if os.name == "nt":
        for name in ("ollama.exe", "ollama app.exe"):
            subprocess.run(["taskkill", "/F", "/IM", name], capture_output=True, timeout=20)
    else:
        subprocess.run(["pkill", "-x", "ollama"], capture_output=True, timeout=20)
    for _ in range(20):
        time.sleep(0.5)
        if not ollama_state()["actif"]:
            return True
    return False


def restart_ollama():
    """Stop then restart Ollama with the chosen models folder.

    The models loaded in memory are lost (reloaded at the next question).
    """
    if ACTIVE_TURNS:
        raise ValueError(_t("Une réponse est en cours : attends sa fin avant de redémarrer Ollama."))
    if not stop_ollama():
        raise ValueError(
            _t(
                "Ollama ne s'arrête pas : quitte-le toi-même (icône en bas à droite) puis clique sur « Démarrer Ollama »."
            )
        )
    return start_ollama()


# --------------------------------------------------------------------------- HTTP server
from .icons import (  # noqa: F401, E402  (moved to icons.py: core re-exports its names)
    ICONE_SVG,
    ICONS,
    icon_png,
)


# At most two answers at a time (a single graphics card: more would be slow and risky for memory).
CONCURRENT_TURNS = 2
# Conversation id -> "stop" threading.Event of the running turn (one conversation = one turn at a time).
ACTIVE_TURNS = {}
TURNS_LOCK = threading.Lock()
# Conversation id -> work folder used by its running answer (a single root at a time, see activate_work).
TURNS_ROOT = {}
# key -> text: what Lutin does in the background (updating a sheet...), shown in the status bar of the page.
BACKGROUND_TASKS = {}
TASKS_LOCK = threading.Lock()


class background_task:
    """`with background_task(cle, texte):` reports a background task while it lasts (several at once are possible).

    Never gets in the way: the task is always removed, even on error.
    """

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
        raise ValueError("Pas de fichier de configuration.")
    _config.save({"config": c.parent}, cfg)


def lutin_folders():
    """Lutin's own folders: a work folder can neither contain them nor be inside them."""
    c, cache = config_path(), os.environ.get("LUTIN_PROPOSITIONS")
    return [p for p in (c.parent if c else None, DATA, MEMORY, Path(cache).parent if cache else None) if p]


def set_root(chemin):
    """Change the current work folder. Called with TURNS_LOCK held."""
    new_root = Path(chemin).resolve()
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
        raise ValueError("Choisis au moins un modèle installé.")
    for m in modeles:
        if not RE_MODEL_NAME.match(m):
            raise ValueError("Nom de modèle invalide.")
    # Those of this machine's engine, which the benchmark will measure.
    installed = set(local_engine().modeles()["installes"])
    missing = [m for m in modeles if m not in installed]
    if missing:
        raise ValueError("Ces modèles ne sont pas installés : " + ", ".join(missing))
    with TURNS_LOCK:
        if ACTIVE_TURNS:
            raise ValueError("Une réponse est en cours : le banc d'essai fausserait les mesures. Attends sa fin.")
        if BENCH["en_cours"]:
            raise ValueError("Un banc d'essai est déjà en cours ({}).".format(BENCH["en_cours"]))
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
    """Stop button: trigger the stop of the running turn (the model, the tools and pending approvals all stop)."""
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
    LOGIN_PAGE_TEXTS,
    LOGIN_PAGE,
    main,
)


if __name__ == "__main__":
    main()
