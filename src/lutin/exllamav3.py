"""ExLlamaV3, driven by Lutin through TabbyAPI, its official OpenAI-compatible server (https://github.com/theroyallab/tabbyAPI).

ExLlamaV3 is the successor of ExLlamaV2 (same author, finer "EXL3" model formats, better quality at equal size);
TabbyAPI only loads that one now. It needs an NVIDIA graphics card (Windows or Linux) and Python 3.10 to 3.14.
What this module does, on an explicit click from the user:
  - install: fetch TabbyAPI's code at a given commit (GitHub archive over HTTPS), create a dedicated Python environment
    and install its dependencies there (`pip install .[cu12]`, several GB: torch);
  - start and stop the server (127.0.0.1 only, without a key: the same level of trust as Ollama on this machine, remote
    browsers refused), update it;
  - download an EXL3 model from Hugging Face (`main.py download`) and list the ones that are there.
Nothing is written outside the engine's folder. TabbyAPI has no releases nor tags: the version followed is the one
of the ExLlamaV3 library (its releases), and TabbyAPI's code is pinned by its commit.
**This integration has not been tried by Lutin on a real NVIDIA card**: the commands come from TabbyAPI's documentation."""

import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import colibri, cuda_support, disk_room, updates, external_programs
from .engine_replace import replace_folder
from .i18n import t
from . import app_context as _context

REPO_TABBY = "theroyallab/tabbyAPI"
REPO_LIB = "turboderp-org/exllamav3"
API_COMMIT = f"https://api.github.com/repos/{REPO_TABBY}/commits/main"
API_LIB = f"https://api.github.com/repos/{REPO_LIB}/releases/latest"
URL_ZIP = f"https://codeload.github.com/{REPO_TABBY}/zip/{{}}"
# never another address
HOST = "127.0.0.1"
DEFAULT_PORT = 5000
RE_SHA = re.compile(r"^[0-9a-f]{40}$")
RE_VERSION = re.compile(r"^\d{1,3}(\.\d{1,4}){1,3}$")
RE_REPO_MODEL = re.compile(r"^[A-Za-z0-9][\w.-]{0,60}/[A-Za-z0-9][\w.-]{0,100}$")
RE_REVISION = re.compile(r"^[A-Za-z0-9][\w./-]{0,40}$")
ARCHIVE_MAX_SIZE = 80_000_000
# the progress of a download is read every 1.5 s
INTERVAL_PROGRESS_S = 1.5
# in a model's folder: where it comes from
FILE_ORIGIN = ".lutin.json"
PYTHON_MIN, PYTHON_MAX = (3, 10), (3, 14)


def folder(folders=None):
    """The folder of ExLlamaV3 inside the engines folder."""
    from . import docker_engines

    return docker_engines.base_engines((folders or colibri.config.folders())["donnees"]) / "exllamav3"


def folder_models(folders=None):
    """Where TabbyAPI keeps the models: the folder chosen by the user (dossiers["modeles"]), otherwise the "modeles"
    sub-folder of ExLlamaV3's folder."""
    chosen = (folders or {}).get("modeles")
    return Path(chosen) if chosen else folder(folders) / "modeles"


def folder_tabby(folders=None):
    """The folder of TabbyAPI's code."""
    return folder(folders) / "tabby"


def python_venv(folders=None):
    """The Python program of the dedicated environment."""
    venv = folder(folders) / "venv"
    return venv / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")


def read_version(folders=None):
    """The content of version.json (what was installed), or {}."""
    try:
        data = json.loads((folder(folders) / "version.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def installed(folders=None):
    """{tabby (commit), lib (ExLlamaV3 version)} if TabbyAPI and its environment are there, otherwise None."""
    version = read_version(folders)
    if (folder_tabby(folders) / "main.py").is_file() and python_venv(folders).is_file() and version.get("tabby"):
        return {"tabby": str(version.get("tabby", "")), "lib": str(version.get("lib", ""))}
    return None


def python_compatible(version=None):
    """True if this Python version (default: the running one) is supported by TabbyAPI."""
    v = tuple(version or sys.version_info[:2])
    return PYTHON_MIN <= v <= PYTHON_MAX


def latest_lib_version(http=updates.http_get):
    """The latest published ExLlamaV3 version (X.Y.Z). ValueError if it cannot be read, OSError without a network."""
    cause = ""
    try:
        status, _, body = http(API_LIB, {"Accept": "application/vnd.github+json"})
        if status == 200:
            version = str(json.loads(body.decode("utf-8")).get("tag_name", "")).lstrip("v")
            if not RE_VERSION.match(version):
                raise ValueError(t("Numéro de version d'ExLlamaV3 illisible : {}").format(version[:30]))
            return version
        cause = f"HTTP {status}"
    except OSError as e:
        cause = str(e)
    # the GitHub API refuses (request limit): the public releases page
    try:
        version = (updates.version_from_page(REPO_LIB, http) or "").lstrip("v")
        if RE_VERSION.match(version):
            return version
    except OSError:
        pass
    raise ValueError(
        t("Impossible de lire la dernière version d'ExLlamaV3 ({}). {}").format(cause, updates.followup_error(cause))
    )


def latest_commit(http=updates.http_get):
    """The commit (SHA-1) of TabbyAPI's main branch. ValueError if it cannot be read."""
    cause = ""
    try:
        status, _, body = http(API_COMMIT, {"Accept": "application/vnd.github+json"})
        if status == 200:
            sha = str(json.loads(body.decode("utf-8")).get("sha", ""))
            if not RE_SHA.match(sha):
                raise ValueError(t("Identifiant de version de TabbyAPI illisible."))
            return sha
        cause = f"HTTP {status}"
    except OSError as e:
        cause = str(e)
    # the API refuses (request limit): the public feed of the branch's changes gives the same identifier
    try:
        status, _, body = http(f"https://github.com/{REPO_TABBY}/commits/main.atom", {"Accept": "application/atom+xml"})
        found = re.search(r"Commit/([0-9a-f]{40})", body.decode("utf-8", "replace")) if status == 200 else None
        if found:
            return found.group(1)
    except OSError:
        pass
    raise ValueError(
        t("Impossible de lire le dernier code de TabbyAPI ({}). {}").format(cause, updates.followup_error(cause))
    )


# tokens of conversation kept in video memory when we do not know better (the model sometimes announces 128,000
# or more: its memory alone would exceed the card)
DEFAULT_CONTEXT = 16384


def config_yaml(port, models, contexte=0):
    """TabbyAPI's config.yml: local address, no key (reserved for this machine), no web page, no browser origin
    admitted, the model loaded on request.

    `contexte`: the conversation length kept in video memory (the one of Lutin's settings) and a compressed
    conversation memory (Q8). Without this, TabbyAPI reserves the maximum length of the model (262,144 tokens for a
    recent Qwen) and refuses to load it ("Insufficient VRAM in split for model and cache").
    A model loaded on request only inherits these three settings if they are named in `use_as_default` (TabbyAPI
    ignores them otherwise, and says so in its log).
    `cache_size` is the size of the cache: a multiple of 256, at least `max_seq_len`."""
    contexte = int(contexte or 0)
    contexte = max(2048, min(262144, contexte)) if contexte else DEFAULT_CONTEXT
    cache = -(-contexte // 256) * 256
    path = Path(models).as_posix()
    if "#" in path or "\n" in path or path.startswith(("'", '"')):
        raise ValueError(
            t(
                "Le chemin du dossier des modèles contient un caractère que TabbyAPI ne sait pas lire ('#', guillemet ou retour à la ligne)."
            )
        )
    return (
        f"network:\n  host: {HOST}\n  port: {int(port)}\n  disable_auth: true\n  allowed_origins: []\n  web_ui: false\n"
        f"logging:\n  log_auth_keys: false\nmodel:\n  model_dir: {path}\n  inline_model_loading: true\n  use_as_default: [max_seq_len, cache_size, cache_mode]\n"
        f"  max_seq_len: {contexte}\n  cache_size: {cache}\n  cache_mode: Q8\n"
    )


def _follow(proc, dire, annule=lambda: False):
    """Passes on each line written by the command; returns (code, last lines). A cancellation stops the command."""
    last_lines = []
    try:
        for line in proc.stdout:
            line = line.strip()
            if line:
                last_lines = [*last_lines, line][-12:]
                dire(line[:200])
            if annule():
                proc.terminate()
                break
        code = proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
    return code, last_lines


def _download_zip(sha, destination, opener=urllib.request.urlopen):
    """Downloads TabbyAPI's archive at this commit, refusing any redirect away from GitHub."""
    req = urllib.request.Request(URL_ZIP.format(sha), headers={"User-Agent": "Lutin"})
    with opener(req, timeout=60) as response:
        if urllib.parse.urlparse(str(response.geturl())).hostname not in ("codeload.github.com", "github.com"):
            raise ValueError(t("Le code de TabbyAPI a été redirigé hors de GitHub : refusé."))
        body = response.read(ARCHIVE_MAX_SIZE + 1)
    if len(body) > ARCHIVE_MAX_SIZE or len(body) < 100:
        raise ValueError(t("L'archive de TabbyAPI est vide ou trop grosse : refusée."))
    Path(destination).write_bytes(body)


def version_lib(folders=None, spawn=subprocess.run):
    """The ExLlamaV3 version installed in the dedicated environment (`pip show`), or ''."""
    try:
        result = spawn(
            [str(python_venv(folders)), "-m", "pip", "show", "exllamav3"],
            capture_output=True,
            text=True,
            timeout=60,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    match = re.search(r"^Version:\s*(\S+)", result.stdout or "", re.M)
    return match.group(1) if match and RE_VERSION.match(match.group(1)) else ""


INSTALL_STEPS = 5


def _venv_version(venv):
    """The version of Python of the dedicated environment, as (3, 12): uv may have created it with its own."""
    try:
        text = (Path(venv) / "pyvenv.cfg").read_text(encoding="utf-8")
    except OSError:
        text = ""
    found = re.search(r"^version(?:_info)?\s*=\s*(\d+)\.(\d+)", text, re.MULTILINE)
    return (int(found.group(1)), int(found.group(2))) if found else tuple(sys.version_info[:2])


def dependency_group(code, python=None, facts=None):
    """The group of dependencies to install ("cu12", "cu13"…), read in the code of TabbyAPI just downloaded.

    Each group names the files of torch and ExLlamaV3 for some versions of Python only: taking one without a file for
    this Python installs an engine without its library. "cu12" when the code does not say."""
    python = "{}.{}".format(*(python or sys.version_info[:2]))
    try:
        project = tomllib.loads((Path(code) / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        groups = {
            int(match.group(1)): list(lines)
            for name, lines in project["optional-dependencies"].items()
            if (match := re.fullmatch(r"cu(\d\d)", name))
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "cu12"
    ready = [
        major
        for major, lines in groups.items()
        if any(str(line).startswith("exllamav3") and f"python_version == '{python}'" in str(line) for line in lines)
    ]
    if not ready:
        return "cu12"
    usable = cuda_support.order(ready, facts or cuda_support.read())
    if not usable:
        raise ValueError(
            t(
                "ExLlamaV3 n'existe pour cette version de Python ({}) qu'avec CUDA {} : mets à jour le pilote de ta carte NVIDIA (nvidia.com/drivers), puis relance l'installation. Si ta carte est d'avant les RTX 20, utilise llama.cpp ou Ollama."
            ).format(python, min(ready))
        )
    return f"cu{usable[0]}"


def install(
    folders=None,
    port=DEFAULT_PORT,
    dire=print,
    http=updates.http_get,
    opener=urllib.request.urlopen,
    spawn=subprocess.Popen,
    annule=lambda: False,
    executor=subprocess.run,
    installer_uv=None,
    etape=None,
    contexte=0,
):
    """Installs (or updates) TabbyAPI + ExLlamaV3. Returns {tabby, lib}. Long: torch weighs several GB.

    A clear ValueError is raised at each step that fails. `etape(n, total)` is called at the start of each of the
    INSTALL_STEPS steps: the page turns it into a bar, and each text announces "Étape n/total"."""
    if not python_compatible():
        raise ValueError(
            t("Python {}.{} n'est pas pris en charge par TabbyAPI (3.10 à 3.14).").format(*sys.version_info[:2])
        )

    def step(n, text):
        if etape:
            etape(n, INSTALL_STEPS)
        dire(t("Étape {}/{} : {}").format(n, INSTALL_STEPS, text))

    base = folder(folders)
    base.mkdir(parents=True, exist_ok=True)
    step(1, t("recherche du dernier code de TabbyAPI…"))
    sha = latest_commit(http)
    target = folder_tabby(folders)
    with tempfile.TemporaryDirectory(prefix="lutin-tabby-") as tmp:
        archive = Path(tmp) / "tabby.zip"
        step(2, t("téléchargement de TabbyAPI ({})…").format(sha[:7]))
        _download_zip(sha, archive, opener)
        partial = base / "tabby.partiel"
        shutil.rmtree(partial, ignore_errors=True)
        try:
            colibri.extract(archive, partial)
            root = next(
                (
                    p
                    for p in [partial, *partial.iterdir()]
                    if p.is_dir() and (p / "main.py").is_file() and (p / "pyproject.toml").is_file()
                ),
                None,
            )
            if root is None:
                raise ValueError(t("TabbyAPI est introuvable dans l'archive."))
        except Exception:
            shutil.rmtree(partial, ignore_errors=True)
            raise
        replace_folder(root, target)
        shutil.rmtree(partial, ignore_errors=True)
    venv = base / "venv"
    if not python_venv(folders).is_file():
        step(3, t("création de l'environnement Python dédié…"))
        # the Windows installer's Python has no "venv": uv replaces it, installed when needed
        external_programs.create_venv(venv, folders, dire, executor, installer_uv)
    else:
        step(3, t("environnement Python dédié déjà là."))
    step(
        4,
        t(
            "installation des dépendances (torch et ExLlamaV3 : plusieurs Go, plusieurs minutes — la ligne ci-dessous montre ce que pip fait)…"
        ),
    )
    proc = spawn(
        [
            str(python_venv(folders)),
            "-m",
            "pip",
            "install",
            "-U",
            f".[{dependency_group(target, _venv_version(venv))}]",
        ],
        cwd=str(target),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    code, last_lines = _follow(
        proc,
        lambda line: dire(t("Étape {}/{} : installation des dépendances — {}").format(4, INSTALL_STEPS, line)),
        annule,
    )
    if code != 0 and not annule():
        raise ValueError(
            t("L'installation des dépendances a échoué (code {}). Fin du message :\n{}").format(
                code, "\n".join(last_lines[-6:])
            )
        )
    step(5, t("vérification et réglages…"))
    lib = version_lib(folders, executor)
    folder_models(folders).mkdir(parents=True, exist_ok=True)
    (target / "config.yml").write_text(config_yaml(port, folder_models(folders), contexte), encoding="utf-8")
    (base / "version.json").write_text(
        json.dumps({"tabby": sha, "lib": lib, "installe": time.strftime("%Y-%m-%d %H:%M")}), encoding="utf-8"
    )
    return {"tabby": sha, "lib": lib}


def responds(port):
    """Does the TabbyAPI server answer on /v1/models? (plain HTTP, on the local loop only)"""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{int(port)}/v1/models", timeout=3) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def start(
    port=DEFAULT_PORT,
    folders=None,
    attente_s=240,
    spawn=subprocess.Popen,
    repond_=responds,
    sleeper=time.sleep,
    contexte=0,
):
    """Writes config.yml (with the requested port), runs TabbyAPI's `main.py` in its environment, then waits for
    /v1/models to answer (the first start loads torch: it is long)."""
    if repond_(port):
        return port
    if not installed(folders):
        raise ValueError(t("ExLlamaV3 n'est pas installé : installe-le d'abord (Modèles › Moteurs)."))
    tabby, base = folder_tabby(folders), folder(folders)
    (tabby / "config.yml").write_text(config_yaml(port, folder_models(folders), contexte), encoding="utf-8")
    journal = base / "tabby.log"
    extra = (
        {
            "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        }
        if os.name == "nt"
        else {"start_new_session": True}
    )
    with open(journal, "wb") as output:
        # UTF-8: on Windows, a log redirected to a file is otherwise written in the system code page, and TabbyAPI's
        # loading bar (drawing characters) then makes the model load fail ("'charmap' codec can't encode character").
        proc = spawn(
            [str(python_venv(folders)), "main.py"],
            cwd=str(tabby),
            stdout=output,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1"),
            **extra,
        )
    (base / "tabby.pid").write_text(str(proc.pid), encoding="utf-8")
    deadline = time.time() + attente_s
    while time.time() < deadline:
        if proc.poll() is not None:
            journal_tail = journal.read_text(encoding="utf-8", errors="replace")[-600:] if journal.exists() else ""
            raise ValueError(t("TabbyAPI s'est arrêté au démarrage. Fin de son journal :\n{}").format(journal_tail))
        if repond_(port):
            return port
        sleeper(1)
    raise ValueError(t("TabbyAPI ne répond pas après {} s (son journal : {}).").format(attente_s, journal))


def stop(folders=None, tuer=None):
    """Stops TabbyAPI (and its sub-processes) from the process number noted at start-up.

    Returns True if there was something to stop, or if nothing was running."""
    if tuer is None:
        from .tools import kill_tree as tuer
    pid_file = folder(folders) / "tabby.pid"
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return True
    try:
        tuer(pid)
    finally:
        try:
            pid_file.unlink()
        except OSError:
            pass
    return True


def uninstall(folders=None):
    """Removes the program (code and environment); the downloaded models stay in their folder."""
    stop(folders)
    for name in ("tabby", "venv", "tabby.partiel"):
        shutil.rmtree(folder(folders) / name, ignore_errors=True)
    for name in ("version.json", "tabby.pid", "tabby.log"):
        try:
            (folder(folders) / name).unlink()
        except OSError:
            pass


def name_folder_model(depot, revision=""):
    """The folder where `main.py download` keeps a model: the repository name, followed by "_revision" when a
    revision is asked for."""
    name = str(depot).split("/")[-1]
    return name + ("_" + revision if revision else "")


def _folders_models(folders):
    """The names of the sub-folders of the models folder (empty if it cannot be read)."""
    try:
        return {path.name for path in folder_models(folders).iterdir() if path.is_dir()}
    except OSError:
        return set()


def note_model(folders, nom, depot, revision, commit):
    """Keeps where a downloaded model comes from (repository, revision, fingerprint of the revision).

    Without this, it would be impossible to say later that a newer version exists."""
    try:
        (folder_models(folders) / nom / FILE_ORIGIN).write_text(
            json.dumps({"depot": depot, "revision": revision, "commit": commit}), encoding="utf-8"
        )
    except OSError:
        pass


def origin_model(folders, nom):
    """{depot, revision, commit} of a model downloaded by Lutin, {} otherwise (a model put there by hand)."""
    try:
        data = json.loads((folder_models(folders) / nom / FILE_ORIGIN).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: str(data.get(k, "")) for k in ("depot", "revision", "commit")} if isinstance(data, dict) else {}


def bytes_folder(path):
    """The bytes already in a folder, including the files being downloaded (Hugging Face's are in a hidden sub-folder)."""
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def _follow_size(target, total, dire, progress, stop_event):
    """Every 1.5 s: "3,2 / 14,8 Go (21 %) · 45 Mo/s".

    TabbyAPI's downloader writes a bar on ONE line that rewrites itself. Without this, nothing was shown until the
    end."""

    def gb(value):
        return str(round(value / 1e9, 1)).replace(".", ",")

    last, t0, speed = bytes_folder(target), time.monotonic(), 0.0
    while not stop_event.wait(INTERVAL_PROGRESS_S):
        # a file that changes name at the very end can make the size dip: the bar never goes back
        now = max(bytes_folder(target), last)
        t1 = time.monotonic()
        speed = 0.6 * speed + 0.4 * ((now - last) / max(0.1, t1 - t0)) if now >= last else speed
        last, t0 = now, t1
        text = (
            t("Téléchargement : {} / {} Go ({} %)").format(gb(now), gb(total), min(100, round(100 * now / total)))
            if total
            else t("Téléchargement : {} Go reçus").format(gb(now))
        )
        if speed > 0:
            text += " · {} {}".format(round(speed / 1e6), t("Mo/s"))
        progress(now, total)
        dire(text)


def download_model(
    depot,
    revision="",
    folders=None,
    dire=print,
    spawn=subprocess.Popen,
    annule=lambda: False,
    http=updates.http_get,
    progres=None,
    port=DEFAULT_PORT,
    contexte=0,
):
    """`main.py download <owner/model> [--revision X]`: TabbyAPI's downloader (Hugging Face) into the models folder.

    `progres(bytes, total)` is the real progress. The downloader reads the models folder from config.yml: it is
    rewritten with the server's port and conversation window (`port`, `contexte`), not with the defaults, otherwise
    the next start would no longer reserve what the settings ask for."""
    depot, revision = str(depot or "").strip(), str(revision or "").strip()
    if not RE_REPO_MODEL.match(depot):
        raise ValueError(t("Nom de dépôt invalide : écris « propriétaire/modèle » (Hugging Face)."))
    if revision and not RE_REVISION.match(revision):
        raise ValueError(t("Révision invalide : {}").format(revision[:40]))
    if not installed(folders):
        raise ValueError(t("ExLlamaV3 n'est pas installé : installe-le d'abord (Modèles › Moteurs)."))
    tabby = folder_tabby(folders)
    (tabby / "config.yml").write_text(config_yaml(port, folder_models(folders), contexte), encoding="utf-8")
    before = _folders_models(folders)
    # The folder is named here, not left to TabbyAPI: without "--folder-name" it writes to the name of the repository,
    # and Lutin, watching "name_revision" to show the progress, saw nothing until the end. Two quantizations of one
    # repository also refused each other.
    cmd = [
        str(python_venv(folders)),
        "main.py",
        "download",
        depot,
        "--folder-name",
        name_folder_model(depot, revision),
    ] + (["--revision", revision] if revision else [])
    proc = spawn(
        cmd,
        cwd=str(tabby),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    stop_event, follower = threading.Event(), None
    if progres is not None:
        try:
            from . import exllamav3_catalog

            total = int(exllamav3_catalog.revision_size(depot, revision or "main", http))
        except (ValueError, OSError):
            # unknown size: we show what is received, without a percentage
            total = 0
        target = folder_models(folders) / name_folder_model(depot, revision)
        try:
            disk_room.require(target, total - bytes_folder(target))
        except disk_room.NoRoom as error:
            raise ValueError(str(error)) from error
        follower = threading.Thread(
            target=_follow_size,
            args=(folder_models(folders) / name_folder_model(depot, revision), total, dire, progres, stop_event),
            daemon=True,
            name="exl3-progression",
        )
        follower.start()
    try:
        code, last_lines = _follow(proc, dire, annule)
    finally:
        stop_event.set()
    if code != 0 and not annule():
        raise ValueError(
            t("Le téléchargement du modèle a échoué (code {}). Fin du message :\n{}").format(
                code, "\n".join(last_lines[-6:])
            )
        )
    if code == 0:
        new = _folders_models(folders) - before
        name = name_folder_model(depot, revision)
        name = name if name in new or not new else (sorted(new)[0] if len(new) == 1 else name)
        if (folder_models(folders) / name).is_dir():
            try:
                from . import exllamav3_catalog

                commit = exllamav3_catalog.commit_of(depot, revision or "main", http)
            except (ValueError, OSError):
                commit = ""
            note_model(folders, name, depot, revision, commit)
    return True


def remove_model(nom, folders=None):
    """Deletes a downloaded model (its folder, and nothing else). The name is that of a direct sub-folder of the
    models folder."""
    nom = str(nom or "")
    if not nom or nom in (".", "..") or "/" in nom or "\\" in nom:
        raise ValueError(t("Nom de modèle invalide."))
    root = folder_models(folders)
    target = root / nom
    if not target.is_dir() or target.parent.resolve() != root.resolve():
        raise ValueError(t("Ce modèle n'est pas dans le dossier des modèles d'ExLlamaV3."))
    to_delete = root / (".suppression-" + nom + "-" + secrets.token_hex(3))
    # PermissionError here = a file is in use (a running server): NOTHING was touched, the model stays whole.
    # Deleting file by file used to leave it without config.json: "gone" from the list, but still on the disk.
    os.replace(target, to_delete)
    shutil.rmtree(to_delete, ignore_errors=True)
    return True


def clean_removals(folders=None):
    """Erases what interrupted removals left behind (folders named ".suppression-…")."""
    try:
        for path in folder_models(folders).iterdir():
            if path.is_dir() and path.name.startswith(".suppression-"):
                shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


# (path, size, date) -> is the file shorter than what its header announces?
_TRUNCATED = {}


def truncated_safetensors(f):
    """True if this .safetensors file announces data beyond its end: an interrupted download.

    TabbyAPI then failed on loading ("Tensor ... extends past end of file: needs 6212421986 bytes"), on a model listed
    as complete. False if the header cannot be read: unknown is not truncated."""
    try:
        state = f.stat()
    except OSError:
        return False
    key = (str(f), state.st_size, state.st_mtime)
    if key in _TRUNCATED:
        return _TRUNCATED[key]
    truncated = False
    try:
        with open(f, "rb") as handle:
            size = struct.unpack("<Q", handle.read(8))[0]
            if 0 < size <= 100 * 1024**2 and 8 + size <= state.st_size:
                header = json.loads(handle.read(size).decode("utf-8"))
                end = max(
                    (
                        info["data_offsets"][1]
                        for name, info in header.items()
                        if name != "__metadata__"
                        and isinstance(info, dict)
                        and isinstance(info.get("data_offsets"), list)
                        and len(info["data_offsets"]) == 2
                        and isinstance(info["data_offsets"][1], int)
                    ),
                    default=0,
                )
                truncated = 8 + size + end > state.st_size
    except (OSError, ValueError, struct.error, AttributeError):
        truncated = False
    _TRUNCATED[key] = truncated
    return truncated


def list_models(folders=None):
    """The downloaded models: [{nom, taille_go, depot, revision, commit}].

    A folder with a config.json; depot/revision/commit are empty for a model put there by hand."""
    out = []
    root = folder_models(folders)
    clean_removals(folders)
    try:
        candidates = sorted(
            p
            for p in root.iterdir()
            if p.is_dir()
            and not p.name.startswith(".")
            and ((p / "config.json").is_file() or next(p.glob("*.safetensors"), None) is not None)
        )
    except OSError:
        return []
    for path in candidates:
        size = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
        incomplete = not (path / "config.json").is_file() or any(
            truncated_safetensors(f) for f in path.glob("*.safetensors")
        )
        out.append(
            dict(
                {
                    "nom": path.name,
                    "taille_go": round(size / 1e9, 1),
                    "depot": "",
                    "revision": "",
                    "commit": "",
                    "incomplet": incomplete,
                },
                **origin_model(folders, path.name),
            )
        )
    return out


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _TRUNCATED)
