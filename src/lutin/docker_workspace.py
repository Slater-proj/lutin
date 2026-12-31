"""The Docker workspace (V2 X-2, ADR 0026, EXECUTION-004): an optional, hardened container to run the commands of a task.

Docker is never assumed. `detect` says whether the docker program is found and its daemon answers (cached for
CACHE_S seconds), and why not when it does not. A person chooses a Docker workspace for a folder (a project folder or
an ephemeral workspace, `open_workspace`); the choice is kept in the data folder (`docker_workspaces/<id>.json`) and
the folder is then "a Docker workspace": the command tool runs its commands in the container, after the same decision
and approval as on the host (`tools.commands.run_tool`). If Docker is not usable then, the command is refused: it
never falls back to the host. A folder nobody opened as a Docker workspace is not touched by any of this.

The container, one per workspace, is made at the first command (not at the opening) and removed with the workspace,
and when Lutin stops. It carries the labels `lutin.owner=lutin` and `lutin.workspace=<id>`; listing and cleaning
only ever go through those labels, so a container of another tool is never seen. It is started hardened:

- no network (`--network none`), unless the setting `docker_reseau` allows it and strict offline mode is not on;
- every capability dropped, `no-new-privileges`, a limit of processes, memory and CPUs;
- a read-only root file system with a tmpfs `/tmp`, and a user that is not root (the person's own ids on Linux);
- exactly one mount: the workspace folder at `/work`. Never the Docker socket, the data folder, the home folder or any
  other host path (a folder that would expose them is refused);
- no variable of Lutin's reaches the docker program (`child_env`), and none is given to the container but HOME.

Lutin never pulls an image: a missing image is an error that says so (a pull is a network action the person does).
The image is the setting `docker_image`.

A command runs with `docker exec`, through `tools.process.start_process` (same timeout, bounded output and stop as on
the host). Stopping the `docker exec` program does not stop what runs in the container, so each exec carries a token in
its environment and a stop or a timeout then runs a small script in the container that kills the processes holding that
token (the exec's own, never another's).

Docker shares the host's kernel: this is a reduction of what a program can reach, not a security boundary.
"""

import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from collections import namedtuple
from pathlib import Path

from . import app_context as _context
from . import child_env
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

INFO_TIMEOUT = 8
COMMAND_TIMEOUT = 60
KILL_TIMEOUT = 15
CACHE_S = 30
PIDS_LIMIT = 256
MEMORY = "2g"
CPUS = 2  # at most: Docker refuses more CPUs than the machine has
TMP_SIZE = "256m"
WORK = "/work"
FALLBACK_USER = "1000:1000"
OWNER_LABEL = "lutin.owner=lutin"
WORKSPACE_LABEL = "lutin.workspace"
TOKEN_VAR = "DW_EXEC_TOKEN"
# What the docker program needs to find its daemon (no secret): never anything of Lutin's.
CLIENT_VARS = ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY")
RE_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@-]{0,199}$")
RE_IDENT = re.compile(r"^[0-9a-f]{12}$")
RE_CONTAINER = re.compile(r"^[0-9a-f]{12,64}$")
REPORT_FORMAT = '{{.ID}}|{{.Label "' + WORKSPACE_LABEL + '"}}|{{.State}}|{{.Size}}'

CACHE = {}  # "detect" -> (time, docker program, status)
RUNNING = {}  # workspace id -> id of the container this process made for it
LOCK = threading.Lock()
MAKE_LOCK = threading.Lock()  # one container is made at a time

Exec = namedtuple("Exec", "argv env kill")


class DockerError(ValueError):
    """A refusal said to the person (the message is translated); `code` is `not_found`, `unavailable`, `no_image`,
    `bad_image`, `refused` or `failed`."""

    def __init__(self, message, code="refused"):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------------------------------------ the docker program
def docker_exe():
    """The docker program: LUTIN_DOCKER_EXE (the tests, or a person with an unusual install), else the one on the
    search path; None when there is none."""
    return shutil.which(os.environ.get("LUTIN_DOCKER_EXE") or "docker")


def client_env():
    """The environment of the docker program: the minimal one of `child_env`, plus where its daemon is."""
    given = {
        name: os.environ[name]
        for name in CLIENT_VARS
        if os.environ.get(name) and not (name == "DOCKER_HOST" and "@" in os.environ[name])
    }
    return child_env.minimal(given)


def _docker(args, timeout=COMMAND_TIMEOUT):
    """The docker program with fixed arguments (no shell): (code, stdout, stderr). 127: no program; 124: no answer."""
    from .tools.process import kill_tree

    exe = docker_exe()
    if not exe:
        return 127, "", ""
    try:
        run = subprocess.Popen(
            [exe, *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=client_env(),
            **({} if os.name == "nt" else {"start_new_session": True}),
        )
    except OSError:
        return 127, "", ""
    try:
        out, err = run.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(run.pid)
        try:
            run.communicate(timeout=5)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            pass
        return 124, "", ""
    return run.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


# ------------------------------------------------------------------------------------------------------- detection
def _classify(text):
    low = text.lower()
    if "permission denied" in low or "access is denied" in low or "got permission denied" in low:
        return "denied"
    if any(
        word in low
        for word in (
            "cannot connect",
            "is the docker daemon running",
            "error during connect",
            "docker_engine",
            "connection refused",
            "no such file or directory",
            "failed to connect",
        )
    ):
        return "daemon_down"
    return "error"


def _probe():
    if not docker_exe():
        return {"available": False, "reason": "no_cli", "version": ""}
    code, out, err = _docker(["info", "--format", "{{.ServerVersion}}"], INFO_TIMEOUT)
    if code == 124:
        return {"available": False, "reason": "timeout", "version": ""}
    if code == 127:
        return {"available": False, "reason": "no_cli", "version": ""}
    if code != 0:
        return {"available": False, "reason": _classify(out + err), "version": ""}
    return {"available": True, "reason": "", "version": out.strip()[:40]}


def detect(force=False):
    """{available, reason, version}: is Docker usable. `reason` is "", `no_cli`, `daemon_down`, `denied`, `timeout`
    or `error`. Cached for CACHE_S seconds (`force` asks again)."""
    exe = docker_exe()
    now = time.monotonic()
    with LOCK:
        cached = CACHE.get("detect")
    if cached and not force and cached[1] == exe and now - cached[0] < CACHE_S:
        return dict(cached[2])
    status = _probe()
    with LOCK:
        CACHE["detect"] = (now, exe, status)
    return dict(status)


def message(status):
    """Why Docker is not usable, in the person's language (read at each call: the language can change); "" when it is."""
    return {
        "no_cli": _t("Docker n'est pas installé (le programme « docker » est introuvable)."),
        "daemon_down": _t(
            "Docker est installé mais ne tourne pas : lance Docker (Docker Desktop, ou le service docker) puis réessaie."
        ),
        "denied": _t(
            "Docker est installé mais tu n'as pas le droit de l'utiliser : ajoute ton compte au groupe « docker » (Linux) ou lance Docker Desktop."
        ),
        "timeout": _t("Docker ne répond pas assez vite : vérifie qu'il est lancé, puis réessaie."),
        "error": _t("Docker ne répond pas comme prévu : lance « docker info » dans un terminal pour voir pourquoi."),
    }.get(status.get("reason"), "")


def require():
    """Docker must be usable now, else a DockerError (code `unavailable`) that says why."""
    status = detect()
    if not status["available"]:
        raise DockerError(_t("L'espace Docker n'est pas utilisable : {}").format(message(status)), "unavailable")


# -------------------------------------------------------------------------------------------------------- settings
def check_image_name(name):
    """The image name, or a DockerError: it can neither be an option nor hold a space or a command."""
    name = str(name or "")
    if not RE_IMAGE.match(name):
        raise DockerError(_t("Nom d'image Docker invalide : « {} ».").format(name[:60]), "bad_image")
    return name


def settings():
    """(image, network): the setting `docker_image`, and whether the container may use the network (the setting
    `docker_reseau`, never in strict offline mode)."""
    from . import offline

    current = _m.settings()
    image = check_image_name(current.get("docker_image"))
    return image, bool(current.get("docker_reseau")) and not offline.is_active()


def _check_image_present(image):
    code, out, err = _docker(["image", "inspect", "--format", "{{.Id}}", image], INFO_TIMEOUT)
    if code != 0:
        # a Docker that is slow, or that stopped since, says nothing of the image: it must not be called missing
        reason = {124: "timeout", 127: "no_cli"}.get(code) or _classify(out + err)
        if reason != "error":
            raise DockerError(
                _t("L'espace Docker n'est pas utilisable : {}").format(message({"reason": reason})), "unavailable"
            )
        raise DockerError(
            _t(
                "L'image Docker « {} » n'est pas sur cette machine. Lutin ne télécharge jamais d'image tout seul : télécharge-la toi-même (docker pull {}) ou choisis une autre image dans les réglages."
            ).format(image, image),
            "no_image",
        )


# -------------------------------------------------------------------------------------------------------- records
def folder():
    return _m.DATA / "docker_workspaces"


def _check_ident(ident):
    ident = str(ident or "")
    if not RE_IDENT.match(ident):
        raise DockerError(_t("Espace Docker inconnu."), "not_found")
    return ident


def _record_path(ident):
    return folder() / (_check_ident(ident) + ".json")


def read(ident):
    try:
        return json.loads(_record_path(ident).read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        raise DockerError(_t("Espace Docker inconnu."), "not_found") from None


def listing():
    out = []
    if folder().is_dir():
        for path in sorted(folder().glob("*.json")):
            try:
                out.append(json.loads(path.read_bytes().decode("utf-8")))
            except (OSError, ValueError):
                continue
    return out


def describe(record):
    return {k: record[k] for k in ("id", "folder", "source", "label", "opened")}


def _same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def for_folder(path):
    """The Docker workspace of this folder, or None (the usual case: one stat when nobody chose Docker)."""
    if not folder().is_dir():
        return None
    try:
        resolved = str(Path(path).resolve())
    except OSError:
        return None
    for record in listing():
        if _same(record.get("folder", ""), resolved):
            return record
    return None


def _inside(path, parent):
    return path == parent or parent in path.parents


def _check_folder(path):
    """The resolved folder to mount, or a DockerError: it must exist and must not expose Lutin's data, the person's
    home folder or a whole disk."""
    from . import ephemeral

    try:
        resolved = Path(path).resolve(strict=True)
    except (OSError, ValueError):
        raise DockerError(_t("Ce dossier n'existe pas."), "refused") from None
    if not resolved.is_dir():
        raise DockerError(_t("Ce dossier n'existe pas."), "refused")
    if any(char in str(resolved) for char in ',"\n\r\0'):
        raise DockerError(_t("Ce dossier a un nom que Docker ne peut pas monter (virgule ou guillemet)."), "refused")
    exposed = _t(
        "Ce dossier donnerait accès aux données de Lutin ou à ton dossier personnel : choisis le dossier du projet."
    )
    if resolved == Path(resolved.anchor):
        raise DockerError(exposed, "refused")
    own = ephemeral.folder().resolve()
    for other in (Path.home().resolve(), *(p.resolve() for p in _m.lutin_folders())):
        if _inside(other, resolved):  # the folder is the other one or holds it
            raise DockerError(exposed, "refused")
        if _inside(resolved, other) and other != Path.home().resolve() and own not in resolved.parents:
            raise DockerError(exposed, "refused")  # inside Lutin's data: only the ephemeral workspaces
    return resolved


def open_workspace(path, source="project", label=""):
    """Make `path` a Docker workspace: its description {id, folder, source, label, opened}. The same folder gives the
    same workspace. Docker must be usable and the image present (nothing is pulled). The container is made at the
    first command."""
    resolved = _check_folder(path)
    existing = for_folder(resolved)
    if existing:
        return describe(existing)
    image, _network = settings()
    require()
    _check_image_present(image)
    record = {
        "id": secrets.token_hex(6),
        "folder": str(resolved),
        "source": "ephemeral" if source == "ephemeral" else "project",
        "label": str(label)[:120],
        "opened": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    target = _record_path(record["id"])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(json.dumps(record, ensure_ascii=False, indent=1).encode("utf-8"))
    return describe(record)


# ------------------------------------------------------------------------------------------------------ containers
def _user():
    """The user inside the container: the person's own ids on Linux (so the files made in /work are theirs), never
    root."""
    getuid = getattr(os, "getuid", None)
    if getuid and getuid() > 0:
        return f"{getuid()}:{os.getgid()}"
    return FALLBACK_USER


def _labelled(workspace=""):
    """The ids of the containers that carry Lutin's labels (and the workspace's, when given): the only ones Lutin
    ever lists or removes."""
    args = ["ps", "-a", "--filter", "label=" + OWNER_LABEL]
    if workspace:
        args += ["--filter", f"label={WORKSPACE_LABEL}={workspace}"]
    code, out, _err = _docker([*args, "-q"], COMMAND_TIMEOUT)
    if code == 127:
        return []
    if code != 0:
        raise DockerError(_t("Docker n'a pas pu lister les conteneurs de Lutin."), "failed")
    return [line.strip() for line in out.splitlines() if RE_CONTAINER.match(line.strip())]


def _remove(ids):
    if ids:
        code, _out, _err = _docker(["rm", "-f", *ids], KILL_TIMEOUT * 2)
        if code not in (0, 127):
            raise DockerError(_t("Docker n'a pas pu retirer le conteneur."), "failed")


def containers():
    """The containers that carry Lutin's labels, whatever the workspace: [{id}]."""
    return [{"id": ident} for ident in _labelled()]


def container_report():
    """The containers that carry Lutin's labels, for the diagnostics (read-only): [{id, workspace, state, size}]. `size`
    is what Docker says ("0B (virtual 120MB)"), cut to 60 characters. Raises DockerError when Docker cannot list."""
    code, out, _err = _docker(
        ["ps", "-a", "-s", "--filter", "label=" + OWNER_LABEL, "--format", REPORT_FORMAT], COMMAND_TIMEOUT
    )
    if code == 127:
        return []
    if code != 0:
        raise DockerError(_t("Docker n'a pas pu lister les conteneurs de Lutin."), "failed")
    found = []
    for line in out.splitlines():
        ident, _, rest = line.strip().partition("|")
        workspace, _, rest = rest.partition("|")
        state, _, size = rest.partition("|")
        if RE_CONTAINER.match(ident):
            found.append(
                {"id": ident, "workspace": workspace.strip(), "state": state.strip()[:20], "size": size.strip()[:60]}
            )
    return found


def _is_running(container):
    code, out, _err = _docker(["container", "inspect", "--format", "{{.State.Running}}", container], INFO_TIMEOUT)
    return code == 0 and out.strip() == "true"


def _run_args(record, image, network):
    return [
        "run",
        "-d",
        "--name",
        "lutin-ws-" + record["id"],
        "--label",
        OWNER_LABEL,
        "--label",
        f"{WORKSPACE_LABEL}={record['id']}",
        "--network",
        "bridge" if network else "none",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        str(PIDS_LIMIT),
        "--memory",
        MEMORY,
        "--cpus",
        str(min(CPUS, os.cpu_count() or 1)),
        "--read-only",
        "--tmpfs",
        f"/tmp:rw,size={TMP_SIZE},mode=1777",
        "--user",
        _user(),
        "--workdir",
        WORK,
        "--env",
        "HOME=/tmp",
        "--init",
        "--mount",
        f"type=bind,source={record['folder']},target={WORK}",
        image,
        "tail",
        "-f",
        "/dev/null",
    ]


def ensure_container(record):
    """The id of the workspace's container, made now when it does not exist (or was removed from outside)."""
    with MAKE_LOCK:
        with LOCK:
            known = RUNNING.get(record["id"])
        if known and _is_running(known):
            return known
        with LOCK:
            RUNNING.pop(record["id"], None)
        require()
        image, network = settings()
        _check_image_present(image)
        _remove(_labelled(record["id"]))  # what an earlier run of Lutin left behind for this workspace
        code, out, err = _docker(_run_args(record, image, network))
        ident = out.strip().splitlines()[-1].strip() if out.strip() else ""
        if code != 0 or not RE_CONTAINER.match(ident):
            raise DockerError(
                _t("Docker n'a pas pu démarrer le conteneur : {}").format((err or out).strip()[:300]), "failed"
            )
        with LOCK:
            RUNNING[record["id"]] = ident
        return ident


def _kill_script(token):
    """Kill, in the container, the processes that hold this exec's token in their environment. One line, no double
    quote and no percent sign (it travels as one argument, also through a Windows batch file in the tests). The
    processes are stopped first so that none can start another while the others die."""
    return (
        "pids=; for d in /proc/[0-9]*; do p=${d#/proc/}; [ $p = $$ ] && continue; "
        f"if tr '\\0' '\\n' 2>/dev/null < $d/environ | grep -qx {TOKEN_VAR}={token}; then pids=$pids' '$p; fi; done; "
        "case $pids in '') ;; *) kill -STOP $pids 2>/dev/null; kill -9 $pids 2>/dev/null;; esac; exit 0"
    )


def _kill_exec(container, token):
    _docker(["exec", container, "sh", "-c", _kill_script(token)], KILL_TIMEOUT)


def exec_plan(record, command, shell, secret_env=None):
    """How to run `command` (a text for `sh -c` when `shell`, else an argument list) in the workspace's container:
    Exec(argv, env, kill). `argv` is the `docker exec` program to start (through `process.start_process`), `kill`
    stops what it started in the container. Makes the container if needed; a DockerError says what is wrong.
    `secret_env` ({name: value}, ADR 0046) reach the command as variables: `--env NAME` without its value, which the docker
    program reads from its own environment, so no value is on a command line."""
    container = ensure_container(record)
    token = secrets.token_hex(8)
    inner = ["sh", "-c", command] if shell else [str(part) for part in command]
    named = [part for name in sorted(secret_env or {}) for part in ("--env", name)]
    argv = [docker_exe(), "exec", "--workdir", WORK, "--env", f"{TOKEN_VAR}={token}", *named, container, *inner]
    env = client_env()
    env.update(secret_env or {})
    return Exec(argv, env, lambda: _kill_exec(container, token))


# ----------------------------------------------------------------------------------------------- end of a workspace
def _drop_container(ident):
    """Remove the workspace's containers (by its label) and forget the one this process made."""
    _remove(_labelled(ident))
    with LOCK:
        RUNNING.pop(ident, None)


def destroy(ident):
    """Remove the Docker workspace: its container, then its record. The record stays if the container cannot be
    removed (the cleanup can then still find it). The folder itself is never touched."""
    record = read(ident)
    _drop_container(record["id"])
    try:
        _record_path(record["id"]).unlink()
    except OSError:
        pass
    return {"id": record["id"], "destroyed": True}


def remove_for_folder(path):
    """The workspace's folder is going away: destroy its Docker workspace, if it has one."""
    record = for_folder(path)
    if record:
        destroy(record["id"])


def cleanup():
    """Remove the containers that carry Lutin's labels for one of this data folder's workspaces and that this process
    does not use: what a crash left behind. {removed: [ids]}."""
    records = listing()
    if not records:
        return {"removed": []}
    require()
    with LOCK:
        mine = list(RUNNING.values())
    removed = []
    for record in records:
        removed.extend(
            ident
            for ident in _labelled(record["id"])
            if not any(ident.startswith(m) or m.startswith(ident) for m in mine)
        )
    _remove(removed)
    return {"removed": removed}


def stop_all():
    """Lutin stops: the containers this process made are removed with it."""
    with LOCK:
        ids = list(RUNNING.values())
        RUNNING.clear()
    if ids:
        _docker(["rm", "-f", *ids], KILL_TIMEOUT * 2)


_context.register(__name__, CACHE, RUNNING, close=stop_all)
