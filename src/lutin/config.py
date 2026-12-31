"""Where Lutin keeps its files, and the configuration file (versioned, with migrations).

Four folders, all apart from the program (an update or an uninstall never touches the data):
  config    config.json, paired devices
  donnees   conversations, settings, journal, backups
  memoire   CONTEXTE.md, MEMOIRE.md, skills
  cache     online catalogue, update proposals, partial downloads (can be deleted without loss)
The LUTIN_HOME variable puts everything under one folder (portable mode, tests).
"""

import copy
import json
import os
import platform
import shutil
import sys
import threading
import time
from pathlib import Path

SCHEMA = 1
DEFAULTS = {
    "schema": SCHEMA,
    "installe": False,
    "securite": {"niveau": "local", "port": 8777, "url_publique": "", "proxy_ips": [], "ecoute": ""},
    # `modeles`: the OLLAMA_MODELS folder ('' = Ollama's usual place). `travail`: the main working folder that Lutin may
    # read and change. `travaux`: the other working folders ({id, nom, chemin}). `travail_actif`: the id of the folder
    # chosen in the interface.
    "emplacements": {"modeles": "", "travail": "", "travaux": [], "travail_actif": ""},
    # `choisis`: role -> id installed by the assistant. `ignores`: proposals refused.
    "modeles": {
        "choisis": {},
        "ignores": [],
    },
    "verifier_maj": True,
    # None: the catalogue of Slater-proj/lutin. "": no online catalogue. An https address: your own.
    "catalogue_url": None,
    "avance": False,
    # None: the system language. "fr" or "en" (see lutin.i18n).
    "langue": None,
    # True: anyone already admitted (paired device, proxy user) can configure from the page.
    # Changeable from this machine only.
    "admin_a_distance": False,
    # Strict offline mode: no connection to the Internet (see lutin.offline).
    "hors_ligne": False,
}
# What decides who may enter, changed from this machine alone: a backup put back leaves it as it is.
WHO_ENTERS = ("securite", "admin_a_distance")


def system_info():
    """The system family of this machine: "windows", "linux" or "macos" (default "linux")."""
    return {"Windows": "windows", "Linux": "linux", "Darwin": "macos"}.get(platform.system(), "linux")


def folders(env=None, os_=None):
    """The four folders {config, donnees, memoire, cache} for this system.

    LUTIN_HOME puts everything under one folder (portable mode, Docker, the installer, tests) and wins.
    Without it, LUTIN_DONNEES and LUTIN_MEMOIRE (or their English names LUTIN_DATA, LUTIN_MEMORY) win over the default,
    as they do in `app_context`. Before that, a data folder set by its variable left uv, Node.js, ExLlamaV3, Colibri and
    the backup in the default folder. LUTIN_HOME comes first because the command line sets LUTIN_DONNEES from these
    folders and the programs it starts inherit it: an inherited value must not move a LUTIN_HOME given on purpose.
    """
    env = os.environ if env is None else env
    found = _default_folders(env, os_ or system_info())
    if env.get("LUTIN_HOME"):
        return found
    data = env.get("LUTIN_DONNEES") or env.get("LUTIN_DATA")
    memory = env.get("LUTIN_MEMOIRE") or env.get("LUTIN_MEMORY")
    if data:
        found["donnees"] = Path(data)
        found["memoire"] = Path(data).parent / "memoire"  # beside it, as app_context.Settings.from_env does
    if memory:
        found["memoire"] = Path(memory)
    return found


def _default_folders(env, os_):
    """The default four folders for this system, under LUTIN_HOME when it is set."""
    home = env.get("LUTIN_HOME")
    if home:
        root = Path(home)
        return {
            "config": root / "config",
            "donnees": root / "donnees",
            "memoire": root / "memoire",
            "cache": root / "cache",
        }
    user = Path(env.get("USERPROFILE") or env.get("HOME") or Path.home())
    if os_ == "windows":
        roaming = Path(env.get("APPDATA") or user / "AppData" / "Roaming") / "Lutin"
        local = Path(env.get("LOCALAPPDATA") or user / "AppData" / "Local") / "Lutin"
        return {
            "config": roaming,
            "donnees": roaming / "donnees",
            "memoire": roaming / "memoire",
            "cache": local / "cache",
        }
    if os_ == "macos":
        base = user / "Library" / "Application Support" / "Lutin"
        return {
            "config": base,
            "donnees": base / "donnees",
            "memoire": base / "memoire",
            "cache": user / "Library" / "Caches" / "Lutin",
        }
    config = Path(env.get("XDG_CONFIG_HOME") or user / ".config") / "lutin"
    donnees = Path(env.get("XDG_DATA_HOME") or user / ".local" / "share") / "lutin"
    return {
        "config": config,
        "donnees": donnees,
        "memoire": donnees / "memoire",
        "cache": Path(env.get("XDG_CACHE_HOME") or user / ".cache") / "lutin",
    }


def read_source(env=None):
    """Where Lutin was installed from (an address or a wheel given to pip), for `lutin update`.

    It is the LUTIN_SOURCE variable, else the `source.txt` file that the installer puts next to the private environment.
    """
    env = os.environ if env is None else env
    if env.get("LUTIN_SOURCE"):
        return env["LUTIN_SOURCE"].strip()
    try:
        return (Path(sys.prefix).parent / "source.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


# {starting version: function(dict) -> dict}. A function is added at each schema change, and tested with a
# real old file.
MIGRATIONS = {}


def migrate_config(data):
    """Brings any configuration to the current schema, keeping all that is known. Never fails on an unexpected file."""
    if not isinstance(data, dict):
        return copy.deepcopy(DEFAULTS)
    version = data.get("schema") if isinstance(data.get("schema"), int) else 0
    while version < SCHEMA:
        data = MIGRATIONS.get(version, lambda x: x)(data)
        version += 1
    out = copy.deepcopy(DEFAULTS)
    for name, value in data.items():
        if name in out and isinstance(out[name], dict) and isinstance(value, dict):
            out[name].update(value)
        elif name in out:
            out[name] = value
    out["schema"] = SCHEMA
    return out


def load(paths):
    """The configuration of the folders `paths` (its "config" folder), migrated to the current schema."""
    file = Path(paths["config"]) / "config.json"
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None
    return migrate_config(raw)


_SAVE_LOCK = threading.Lock()


LONG_WAIT = 200  # tries, ten seconds: a file of several gigabytes just written is being read by the antivirus


def replace_retrying(tmp, file, attempts=20):
    """os.replace, retried for a moment.

    On Windows, replacing a file that another thread (or an antivirus, an indexer) has open at that instant fails with
    PermissionError ("Access is denied"), while the same operation succeeds a few milliseconds later.
    """
    for attempt in range(attempts):
        try:
            os.replace(tmp, file)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05)


def save(paths, cfg):
    """Writes `cfg` as the configuration of the folders `paths`. A copy of the previous file is kept as `.bak`."""
    file = Path(paths["config"]) / "config.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    # Two saves at once: one's .bak copy held the file the other was replacing.
    with _SAVE_LOCK:
        _write_locked(file, cfg)


def _write_locked(file, cfg):
    """Writes cfg to `file`. Call under _SAVE_LOCK."""
    text = json.dumps(cfg, ensure_ascii=False, indent=1)
    if file.is_file():
        try:
            shutil.copyfile(file, str(file) + ".bak")  # the previous version stays available
        except OSError:
            pass
    tmp = file.with_name(f"{file.stem}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        replace_retrying(tmp, file)
    finally:
        tmp.unlink(missing_ok=True)


def update_file(file, changes, attempts=20):
    """Merges `changes` into the configuration file `file`, under the save lock (read, change, write in one go).

    A file that exists but cannot be read (held for a moment on Windows) is read again a little later. If it stays
    unreadable, OSError is raised: it is never replaced by the changes alone. (Before, i18n.definir rewrote config.json
    with the language only.) A damaged file starts again from empty.
    """
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    with _SAVE_LOCK:
        cfg = {}
        for attempt in range(attempts):
            try:
                cfg = json.loads(file.read_text(encoding="utf-8"))
                break
            except FileNotFoundError:
                break
            except PermissionError:
                if attempt == attempts - 1:
                    raise
                time.sleep(0.05)
            except ValueError:
                break
        cfg = dict(cfg if isinstance(cfg, dict) else {}, **changes)
        _write_locked(file, cfg)
        return cfg


def prepare(paths):
    """Creates the folders and puts the starting memory files in place (never overwrites the user's own files)."""
    for path in paths.values():
        Path(path).mkdir(parents=True, exist_ok=True)
    from . import i18n

    templates = Path(__file__).resolve().parent / "data"
    if i18n.language() != "fr" and (templates / i18n.language()).is_dir():
        # The starting files exist in the chosen language; without a translation, French.
        templates = templates / i18n.language()
    for name in ("CONTEXTE.md", "MEMOIRE.md"):
        target = Path(paths["memoire"]) / name
        if not target.exists():
            shutil.copyfile(templates / name, target)
