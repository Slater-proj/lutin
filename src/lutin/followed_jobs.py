"""Followed jobs (V2 X-3, RUNTIME-013, EXECUTION-005): a long command runs in the background, the turn goes on.

A job is a command the model asked to follow (`executer` with `suivre`), started only after the same decision and
approval as any command (`tools.commands.run_tool` calls `start` once they are given). Its output goes to a file
(`jobs/<id>.log`, capped at LOG_MAX bytes), its state to `jobs/<id>.json`: command, folder, conversation, process id,
start, end, exit code, reason. The model reads the state and the end of the log, and can cancel a job of its own
conversation. Cancelling kills the job's process tree, never another process (SECURITY-011: the job records its own
process id, and only that tree is killed). At most MAX_RUNNING jobs at once; a job past its timeout is stopped; when
Lutin stops, every running job is stopped with it. A job has the memory and process-count limits of any command
(`process_limits`, V2 EXECUTION-005): a limit hit stops its tree, with the reason `limit`.

A job survives a restart of Lutin that does not stop it (a crash, a kill; a clean stop still stops the jobs, and on
Windows the job object ends the tree when Lutin dies). What the next start needs is in the state file: command,
folder, conversation, process id, start, log path, and `token`, the start time the system gave the process
(`tools.process.start_token`). `recover` runs at start-up: a job whose process is gone, or is not verifiably the
job's (another start time behind the same id, no token in an older record), is marked `lost` with its log kept
readable and its process, if any, left alone; a job whose process still runs with the same start time is
re-attached (`ADOPTED`): status, tail and cancel work, and its timeout and log cap are kept. It is not Lutin's child
any more, so its exit code is unknown (it ends as `lost`, with `adopted` true) and its memory and process-count
limits are no longer watched. Before every kill of a re-attached job the start time is read again: a process id
that another program took meanwhile is never killed (SECURITY-011).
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
ADOPTED = {}  # id -> start token, for the jobs re-attached after a restart (no Popen: not this process's child)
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
    path = _state_path(ident)
    for attempt in range(20):
        try:
            return json.loads(path.read_bytes().decode("utf-8"))
        except PermissionError:
            # Windows: the file is being replaced by `_write` at this very instant; it is there a moment later
            if attempt == 19:
                break
            time.sleep(0.01)
        except OSError:
            break
    raise JobError(_t("Tâche suivie inconnue : {}").format(str(ident)[:40]))


def _write(state):
    """Written beside, then put in place in one step: the page reading the state while the watcher rewrites it gets
    the old state or the new one, never an empty or cut file."""
    from .config import replace_retrying

    path = _state_path(state["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.stem}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(json.dumps(state, ensure_ascii=False, indent=1).encode("utf-8"))
        replace_retrying(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def running_count():
    with LOCK:
        return sum(1 for p in RUNNING.values() if p.poll() is None)


def start(command, shell, cwd, conversation="", timeout=DEFAULT_TIMEOUT_S, limits=None, secret_env=None):
    """Start a command already decided and approved: its state. `command` is an argument list (shell False) or the text
    a shell runs (shell True). `limits`: a `process_limits.Limits` (the settings' when not given). `secret_env`: variables
    of the store of secrets (ADR 0046); the state keeps their names, and the end of the output read here shows the name
    in place of a value (the log file itself holds what the command wrote)."""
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
            env=child_env.minimal(secret_env or None),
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
        "token": process_module().start_token(process.pid),  # tells it from another process that reuses the id
        "log": str(log_path),
        "started": time.time(),
        "ended": None,
        "exit": None,
        "reason": None,
        "timeout": timeout,
        "secret_names": sorted(secret_env or {}),
    }
    _write(state)
    with LOCK:
        RUNNING[ident] = process
        JOB_LIMITS[ident] = limits
    threading.Thread(target=_watch, args=(ident, process, timeout), daemon=True, name="job-" + ident).start()
    return state


def process_module():
    from .tools import process

    return process


def _same(pid, token):
    """Whether the process `pid` is still the one whose start time is `token`."""
    return isinstance(token, str) and bool(token) and process_module().start_token(pid) == token


def _kill_verified(pid, token):
    """Kills the tree of `pid` only when it is still the process recorded for the job (read again now). True when it was."""
    if not _same(pid, token):
        return False
    _kill_pid(pid)
    return True


def _kill_pid(pid):
    from .tools import kill_tree

    try:
        kill_tree(pid)
    except Exception:  # noqa: BLE001
        pass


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
        token = ADOPTED.get(ident)
    state["running"] = state.get("ended") is None and (
        (process is not None and process.poll() is None) or (token is not None and _same(state.get("pid"), token))
    )
    if state.get("ended") is None and not state["running"]:
        state["reason"] = state.get("reason") or "lost"  # Lutin restarted: the job was stopped with it
    state["seconds"] = round((state.get("ended") or time.time()) - state["started"], 1)
    return state


def tail(ident, chars=TAIL_CHARS):
    """The end of the job's output, a secret it was given shown by its name (ADR 0046)."""
    state = read(ident)
    path = folder() / f"{ident}.log"
    given = {}
    if state.get("secret_names"):
        from . import secret_vault

        given = secret_vault.values(state["secret_names"])
    # read a little more than shown, so a value cut at the start is still found whole
    extra = max((len(value) for value in given.values()), default=0)
    try:
        with open(path, "rb") as handle:
            handle.seek(max(0, path.stat().st_size - (chars + extra) * 4))
            text = handle.read().decode("utf-8", "replace")
    except OSError:
        return ""
    if not given:
        return text[-chars:]
    return secret_vault.mask(text[-(chars + extra) :], given)[-chars:]


def cancel(ident, conversation=""):
    """Stop a running job; a conversation can only stop its own."""
    state = read(ident)
    if conversation and state.get("conversation") and state["conversation"] != conversation:
        raise JobError(_t("Cette tâche suivie appartient à une autre conversation."))
    with LOCK:
        process = RUNNING.get(ident)
        token = ADOPTED.get(ident)
    if process is None and token is not None:
        return _cancel_adopted(state, token)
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


def _cancel_adopted(state, token):
    """Stops a re-attached job: only when its process is still the recorded one (else the job is lost, nothing is killed)."""
    ident, pid = state["id"], state.get("pid")
    if _same(pid, token):
        state["reason"] = "cancelled"
        _write(state)
        _kill_verified(pid, token)
        _wait_gone(pid, token)
        _finish_adopted(ident, "cancelled")
    else:
        _finish_adopted(ident, None)
    return status(ident)


def _wait_gone(pid, token, seconds=10):
    end = time.time() + seconds
    while _same(pid, token) and time.time() < end:
        time.sleep(0.1)


def _finish_adopted(ident, reason):
    """The end of a re-attached job: its exit code is not known (it was not Lutin's child), so `lost` unless a reason was
    given or written before (cancelled, timeout...)."""
    with LOCK:
        ADOPTED.pop(ident, None)
    try:
        state = read(ident)
    except (JobError, ValueError):
        return
    if state.get("ended") is None:
        state.update(ended=time.time(), exit=None, reason=state.get("reason") or reason or "lost", adopted=True)
        _write(state)


def _watch_adopted(ident, pid, token, deadline):
    """Watches a re-attached job as `_watch` watches a job of this process, minus the memory and process limits (they
    needed the job object or the session this process no longer holds)."""
    reason = None
    log_path = folder() / f"{ident}.log"
    while _same(pid, token):
        with LOCK:
            if ident not in ADOPTED:
                return  # cancelled or stopped by someone else: they finish it
        if time.time() > deadline:
            reason = "timeout"
        elif log_path.exists() and log_path.stat().st_size > LOG_MAX:
            reason = "log_full"
        if reason:
            _kill_verified(pid, token)
            _wait_gone(pid, token)
            break
        time.sleep(0.5)
    _finish_adopted(ident, reason)


def recover():
    """At start-up: what became of the jobs an earlier Lutin left (see the module's text). Returns the ids re-attached.
    A job of this process, an ended one and one already re-attached are left as they are; a state file that cannot be read
    is skipped."""
    adopted = []
    base = folder()
    for path in sorted(base.glob("j-*.json")) if base.is_dir() else []:
        try:
            state = read(path.stem)
            ident, pid, token = str(state["id"]), state.get("pid"), state.get("token")
            if ident != path.stem or state.get("ended") is not None:
                continue
            with LOCK:
                if ident in RUNNING or ident in ADOPTED:
                    continue
            if _same(pid, token):
                deadline = float(state["started"]) + int(state.get("timeout") or DEFAULT_TIMEOUT_S)
                with LOCK:
                    ADOPTED[ident] = token
                threading.Thread(
                    target=_watch_adopted, args=(ident, pid, token, deadline), daemon=True, name="job-" + ident
                ).start()
                adopted.append(ident)
            else:
                log = path.with_suffix(".log")
                started = float(state["started"])
                try:
                    seen = log.stat().st_mtime  # the last sign of life the job left
                except OSError:
                    seen = started
                state.update(
                    ended=min(time.time(), max(started, seen)), exit=None, reason=state.get("reason") or "lost"
                )
                _write(state)
        except (JobError, ValueError, KeyError, TypeError, OSError):
            continue
    return adopted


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
            # the reason first (as cancel does): the watcher sees the process end as soon as it is killed and would
            # write the state without it
            try:
                state = read(ident)
                state["reason"] = "lutin_stopped"
                _write(state)
            except JobError:
                pass
            _kill(process)
            _finish(ident, None, "lutin_stopped")
    with LOCK:
        adopted = list(ADOPTED.items())
    for ident, token in adopted:
        try:
            pid = read(ident).get("pid")
        except (JobError, ValueError):
            continue
        _kill_verified(pid, token)  # only a process that is still the job's
        _finish_adopted(ident, "lutin_stopped")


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
    if state.get("adopted") and state.get("reason") == "lost":
        head = _t(
            "Tâche suivie {} : terminée pendant que Lutin ne la suivait plus (code de sortie inconnu), après {} s."
        ).format(state["id"], int(state["seconds"]))
    elif state["running"]:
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


_context.register(__name__, RUNNING, JOB_LIMITS, ADOPTED, close=stop_all)
