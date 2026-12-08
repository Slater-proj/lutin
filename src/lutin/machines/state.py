"""State shared by the machines package: constants, the errors raised to the routes, the in-memory tables (probes,
wakes, lists of other machines) and the files of the data folder (`noeud.json`, `machines.json`, `machines.log`).

The tables are module-level objects mutated in place, never rebound: every submodule and the package share the same
objects. Tests point `FOLDER` at a temporary folder (`machines.state.FOLDER`).
"""

import json
import re
import threading
import time
from pathlib import Path
from .. import app_context as _context

STATES = ("injoignable", "reveil_envoye", "joignable", "operationnel")
CODE_TTL_S = 300
MAX_CODES = 3
# A state finding is kept this long: no probe at every message.
PROBE_TTL_S = 10
WAKE_PROBE_TIMEOUT_S = 3.0
# "Does the machine's system answer?" is checked at most every 4 s during a wake.
ON_CHECK_S = 4
# A machine that is not operational yet (off, starting) is probed again quickly: it shows up as soon as it is on.
WAITING_PROBE_TTL_S = 2
PROBE_TIMEOUT_S = 1.5
# How long the node waits for its slow information (PowerShell) before answering a probe: much less than the probe
# timeout, otherwise the probe gives up before the answer.
PROBE_INFO_WAIT_S = 0.4
RE_MAC = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")
RE_ID = re.compile(r"^[0-9a-f]{32}$")
# What the node agrees to pass on to its engine.
CHAT_KEYS = (
    "model",
    "messages",
    "tools",
    "options",
    "think",
    "format",
    "stream",
    "keep_alive",
)


class UnknownMachine(ValueError):
    """No paired machine has this identifier (nothing was tried)."""


class MachineRefused(ValueError):
    """The other machine said no: refused code, right it does not grant, authorization withdrawn."""


class MachineUnreachable(ValueError):
    """The other machine does not answer (off, wrong address, network)."""


class MachineError(ValueError):
    """The other machine answered something other than what was expected."""


# These are ValueErrors: the historical route (/api/machines-*) returns them as 400 as before; /api/v1 derives a
# distinct status from them (ADR 0016).

# Tests replace it; otherwise the data folder of Lutin.
FOLDER = None
LOCK = threading.RLock()
# code (digits) -> expiry instant
CODES = {}
# machine id -> (instant, result)
PROBES = {}
# machine id -> last state written to the log
LAST_STATE = {}
# machine id -> instant of the last wake packet sent
WAKING = {}
# machine id -> text: the wake did not succeed within the delay (five minutes); cleared at the next wake or as soon as
# the machine answers
WAKE_FAILED = {}
# machine id -> (instant, verdict): "the system answers", found during a wake (kept a few seconds: the check costs a
# second or two)
POWERED_ON = {}
# machine id -> instant when it was first seen on during this wake
ON_SINCE = {}


# machines where Lutin has answered during this wake (to say "it is restarting" if it disappears again)
HAS_ANSWERED = {}
# machine id -> instant when Lutin first answered during this wake (without interruption since)
ANSWERED = {}
# The wake is "over" only when Lutin has answered without interruption for this long: a Lutin that restarts just after
# answering does not drop the machine back to "off".
STABLE_ANSWER_S = 25
_WAKES_RESUMED = {"fait": False}
# local address -> (instant, node information)
NODE_INFO = {}
# local address -> event: an information computation is under way
INFO_RUNNING = {}
# Models of the other machines, for the choice list (see remote_models).
REMOTES = {
    "t": 0.0,
    "v": [],
    "en_cours": False,
}
# machine id -> instant when it was asked to shut down (the page's "shutdown" follow-up)
SHUTDOWN = {}
# machine id -> (instant, version before): an update was asked of it
REMOTE_UPDATE = {}
# machine id -> {"modeles": bool, "conv": bool}: what was read again since it answers
SYNC = {}
SHUTDOWN_TIMEOUT_S = 150
SYNC_TIMEOUT_S = 90
UPDATE_TIMEOUT_S = 400
# (machine id, model) -> (instant, capabilities)
REMOTE_CAPABILITIES = {}


def folder():
    """The data folder of the machines files: `FOLDER` when set (tests), otherwise the data folder of Lutin."""
    if FOLDER is not None:
        return Path(FOLDER)
    from .. import core as _m

    return Path(_m.DATA)


def _read(name, default):
    from .. import storage

    # Read again a moment later when Windows holds the file (being replaced).
    return storage.read_json(folder() / name, default)


def _write(name, value):
    from .. import storage

    # Its own temporary file, replacement retried.
    storage.write_atomic(folder() / name, json.dumps(value, ensure_ascii=False, indent=1))


def log_event(text):
    """Write one line in machines.log (no conversation data)."""
    try:
        directory = folder()
        directory.mkdir(parents=True, exist_ok=True)
        with open(directory / "machines.log", "a", encoding="utf-8") as log_file:
            log_file.write("{} {}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except OSError:
        pass


def read_log(n=30):
    """Return the last lines of the machines log."""
    try:
        return (folder() / "machines.log").read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    except OSError:
        return []


CONVERSATIONS = {"t": 0.0, "v": [], "en_cours": False}

# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(
    __name__,
    ANSWERED,
    CODES,
    HAS_ANSWERED,
    INFO_RUNNING,
    LAST_STATE,
    NODE_INFO,
    ON_SINCE,
    POWERED_ON,
    PROBES,
    REMOTE_CAPABILITIES,
    REMOTE_UPDATE,
    SHUTDOWN,
    SYNC,
    WAKE_FAILED,
    WAKING,
)
_context.register(__name__, CONVERSATIONS, REMOTES, _WAKES_RESUMED, initial=True)
