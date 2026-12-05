"""Followed jobs (V2 X-3, RUNTIME-013, EXECUTION-005): a long command runs in the background, the turn goes on.

A job is a command the model asked to follow (`executer` with `suivre`), started only after the same decision and
approval as any command (`tools.commands.run_tool` calls `start` once they are given). Its output goes to a file
(`jobs/<id>.log`, capped at LOG_MAX bytes), its state to `jobs/<id>.json`: command, folder, conversation, process id,
start, end, exit code, reason. The model reads the state and the end of the log, and can cancel a job of its own
conversation. Cancelling kills the job's process tree, never another process (SECURITY-011: the job records its own
process id, and only that tree is killed). At most MAX_RUNNING jobs at once; a job past its timeout is stopped; when
Lutin stops, every running job is stopped with it. A job has the memory and process-count limits of any command
(`process_limits`, V2 EXECUTION-005): a limit hit stops its tree, with the reason `limit`.
"""

import json
import os
import secrets
import subprocess
import threading
import time

from . import app_context as _context
from . import child_env
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

MAX_RUNNING = 4
LOG_MAX = 10_000_000
TAIL_CHARS = 4000
DEFAULT_TIMEOUT_S = 3600
MAX_TIMEOUT_S = 6 * 3600
RUNNING = {}  # id -> Popen, for the jobs of this process
JOB_LIMITS = {}  # id -> process_limits.Limits of a running job (its Windows job object)
LOCK = threading.Lock()


class JobError(ValueError):
    """A refusal said to the model or the person (translated)."""


def folder():
    return _m.DATA / "jobs"


def _state_path(ident):
    if not str(ident).startswith("j-") or not str(ident)[2:].isalnum() or len(str(ident)) > 20:
        raise JobError(_t("Tâche suivie inconnue : {}").format(str(ident)[:40]))
    return folder() / f"{ident}.json"


def read(ident):
    try:
        return json.loads(_state_path(ident).read_bytes().decode("utf-8"))
    except OSError:
        raise JobError(_t("Tâche suivie inconnue : {}").format(str(ident)[:40])) from None


def _write(state):
    path = _state_path(state["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(state, ensure_ascii=False, indent=1).encode("utf-8"))


def running_count():
    with LOCK:
        return sum(1 for p in RUNNING.values() if p.poll() is None)


def start(command, shell, cwd, conversation="", timeout=DEFAULT_TIMEOUT_S, limits=None):
    """Start a command already decided and approved: its state. `command` is an argument list (shell False) or the text
    a shell runs (shell True). `limits`: a `process_limits.Limits` (the settings' when not given)."""
    from . import process_limits

    if limits is None:
        limits = process_limits.Limits.from_settings()
    if running_count() >= MAX_RUNNING:
        raise JobError(_t("Déjà {} tâches suivies en cours : attends-en une ou annule-la.").format(MAX_RUNNING))
    timeout = max(1, min(MAX_TIMEOUT_S, int(timeout or DEFAULT_TIMEOUT_S)))
    ident = "j-" + secrets.token_hex(5)
    folder().mkdir(parents=True, exist_ok=True)
    log_path = folder() / f"{ident}.log"
    with open(log_path, "wb") as log:
        process = subprocess.Popen(
            command,
            shell=shell,
            cwd=cwd,
            env=child_env.minimal(),
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            **({} if os.name == "nt" else {"start_new_session": True}),
            **limits.popen_kwargs(),
        )
    limits.attach(process)
    state = {
        "id": ident,
        "command": command if isinstance(command, str) else " ".join(command),
        "folder": str(cwd or ""),
        "conversation": str(conversation or ""),
        "pid": process.pid,
        "started": time.time(),
        "ended": None,
        "exit": None,
        "reason": None,
        "timeout": timeout,
    }
    _write(state)
    with LOCK:
        RUNNING[ident] = process
        JOB_LIMITS[ident] = limits
    threading.Thread(target=_watch, args=(ident, process, timeout), daemon=True, name="job-" + ident).start()
    return state


def _watch(ident, process, timeout):
    deadline, reason = time.time() + timeout, None
    log_path = folder() / f"{ident}.log"
    with LOCK:
        limits = JOB_LIMITS.get(ident)
    while process.poll() is None:
        if time.time() > deadline:
            reason = "timeout"
        elif log_path.exists() and log_path.stat().st_size > LOG_MAX:
            reason = "log_full"
        elif limits is not None and limits.hit():
            reason = "limit"
        if reason:
            _kill(process)
            break
        time.sleep(0.5)
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        pass
    if reason is None and limits is not None and limits.hit(tail(ident).encode("utf-8"), process.returncode):
        reason = "limit"  # it ended on a limit (on POSIX its output says so): what it left running stops too
        _kill_group(process)
    _finish(ident, process.returncode, reason)


def _kill(process):
    """The job's own process tree: never another process."""
    from .tools import kill_tree

    try:
        kill_tree(process.pid)
    except Exception:  # noqa: BLE001
        try:
            process.kill()
        except OSError:
            pass


def _kill_group(process):
    """POSIX: the process group of a job whose first process has ended (Windows: its job object does it)."""
    if os.name != "nt":
        try:
            os.killpg(process.pid, 9)
        except OSError:
            pass


def _finish(ident, code, reason):
    with LOCK:
        limits = JOB_LIMITS.pop(ident, None)
    if limits is not None:
        # stopped (a limit, a timeout, a cancel, Lutin stopping): what is left of its tree dies with its job; a normal
        # end leaves alone what the command opened on purpose
        limits.close(kill=bool(reason))
    try:
        state = read(ident)
    except JobError:
        return
    if state.get("ended") is None:
        state.update(ended=time.time(), exit=code, reason=state.get("reason") or reason)
        _write(state)
    with LOCK:
        RUNNING.pop(ident, None)


def status(ident):
    """The state, with `running` and the seconds it took or has taken."""
    state = read(ident)
    with LOCK:
        process = RUNNING.get(ident)
    state["running"] = state.get("ended") is None and process is not None and process.poll() is None
    if state.get("ended") is None and not state["running"]:
        state["reason"] = state.get("reason") or "lost"  # Lutin restarted: the job was stopped with it
    state["seconds"] = round((state.get("ended") or time.time()) - state["started"], 1)
    return state


def tail(ident, chars=TAIL_CHARS):
    """The end of the job's output."""
    read(ident)
    path = folder() / f"{ident}.log"
    try:
        with open(path, "rb") as handle:
            handle.seek(max(0, path.stat().st_size - chars * 4))
            return handle.read().decode("utf-8", "replace")[-chars:]
    except OSError:
        return ""


def cancel(ident, conversation=""):
    """Stop a running job; a conversation can only stop its own."""
    state = read(ident)
    if conversation and state.get("conversation") and state["conversation"] != conversation:
        raise JobError(_t("Cette tâche suivie appartient à une autre conversation."))
    with LOCK:
        process = RUNNING.get(ident)
    if process is None or process.poll() is not None:
        return status(ident)
    state["reason"] = "cancelled"
    _write(state)
    _kill(process)
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        pass
    _finish(ident, process.returncode, "cancelled")
    return status(ident)


def listing(conversation=""):
    out = []
    if folder().is_dir():
        for path in sorted(folder().glob("j-*.json")):
            try:
                state = status(path.stem)
            except (JobError, ValueError):
                continue
            if not conversation or state.get("conversation") == conversation:
                out.append(state)
    return out


def stop_all():
    """Lutin stops: every job it started stops with it."""
    with LOCK:
        jobs = list(RUNNING.items())
    for ident, process in jobs:
        if process.poll() is None:
            _kill(process)
            _finish(ident, None, "lutin_stopped")


def tool(ident, action, ctx):
    """The model's `commande_suivie` tool: the state and the end of the output of a job of its conversation, or its
    cancellation."""
    from .core import ToolError

    conversation = str((ctx.get("conv") or {}).get("id") or "")
    try:
        state = read(str(ident or ""))
    except JobError as error:
        raise ToolError(str(error)) from None
    if state.get("conversation") and state["conversation"] != conversation:
        raise ToolError(_t("Cette tâche suivie appartient à une autre conversation."))
    action = str(action or "etat").strip().lower()
    if action == "annuler":
        state = cancel(state["id"], conversation)
        return _t("Tâche suivie {} annulée (elle et ses sous-processus).").format(state["id"])
    if action != "etat":
        raise ToolError(_t("Action inconnue « {} » : « etat » ou « annuler ».").format(action[:20]))
    state = status(state["id"])
    if state["running"]:
        head = _t("Tâche suivie {} : en cours depuis {} s.").format(state["id"], int(state["seconds"]))
    elif state.get("reason") in ("cancelled", "timeout", "log_full", "limit", "lutin_stopped", "lost"):
        head = _t("Tâche suivie {} : arrêtée ({}) après {} s.").format(
            state["id"], _reason(state["reason"]), int(state["seconds"])
        )
    else:
        head = _t("Tâche suivie {} : finie, code de sortie {}, en {} s.").format(
            state["id"], state.get("exit"), int(state["seconds"])
        )
    return head + "\n" + _t("Fin de sa sortie :") + "\n" + (tail(state["id"]) or _t("(rien pour l'instant)"))


def _reason(code):
    """Why a job stopped, in the person's language (read at each call: the language can change)."""
    return {
        "cancelled": _t("annulée"),
        "timeout": _t("délai dépassé"),
        "log_full": _t("sortie trop longue"),
        "limit": _t("limite de mémoire ou de processus atteinte"),
        "lutin_stopped": _t("Lutin s'est arrêté"),
        "lost": _t("Lutin a redémarré"),
    }.get(code, code)


_context.register(__name__, RUNNING, JOB_LIMITS, close=stop_all)
