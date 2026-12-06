"""Machines (decision D7): every Lutin is a node, with no separate agent.

The computer with a graphics card (the node) lends the engine of its machine; the small PC (the main one) routes its
requests to it and, when it cannot be reached, answers with its local engine, SILENTLY.

What the node accepts, and nothing else:
- it is off by default; the owner turns it on (Machines tab), and only when the access level is not "this machine only";
- a machine is added by **explicit validation**: the node shows an 8-digit code (valid 5 minutes, single use) that the
  owner types on the other Lutin. Never an automatic acceptance, never a discovery of the network;
- the code is exchanged for a **node token** (one per machine, kept hashed on the node). That token opens `/api/noeud/*`
  and NOTHING else: no conversations, no files, no settings. It is revoked in one click;
- the node keeps nothing of the requests: it runs its engine and sends the answer back.

What the main machine guarantees:
- before sending any data, it checks that the machine at the address is the one that was paired (node identifier);
  otherwise it answers locally;
- four observable states only: unreachable, wake sent (0.24.0), node reachable, engine operational (the node has this
  model);
- **an unreachable machine produces neither an error nor a warning in the conversation**: the local fallback is silent,
  the state shows on the Machines page and in the log (one line at each change of state).
Routing first, load sharing later; one model is never split between machines.

Submodules: `state` (constants, errors, shared tables, data files), `node` (this machine lends its engine), `client`
(HTTP calls to a node), `registry` (the paired machines), `waking`, `probing` (the four states), `actions` (shut down,
rights, update), `sharing` (conversations, skills, memory), `routing` (remote models and the routing engine).

This package re-exports their names, so `lutin.machines.<name>` keeps working for readers. A function reads the names it
calls from its own submodule: to replace one in a test, patch the submodule that defines it. The calls the tests replace
go through that submodule (`client._json`, `client.request`, `probing.probe`, `probing.watch`), so one patch there
reaches every caller. The test hooks live where they are read: `state.FOLDER` and `waking.HOST_ON`.
"""

# `time` and `urllib` stay reachable as `machines.time` and `machines.urllib`: tests read the clock and the error types
# through the package. They are the shared standard modules, so a patch on them reaches every submodule.
import time  # noqa: F401
import urllib.error  # noqa: F401

from .actions import request_right, shut_down, update_remote  # noqa: F401  (re-exported)
from .client import RE_RELAY_PATH, RELAY_TIMEOUT_S, open_relay, request  # noqa: F401  (re-exported)
from .node import (  # noqa: F401  (re-exported)
    EMPTY_INFO,
    MAX_REQUESTS,
    REQUESTABLE_RIGHTS,
    RIGHTS,
    allowed_body,
    cached_cards,
    machine_name,
    node,
    node_active,
    node_allow_control,
    node_allow_shutdown,
    node_allow_update,
    node_answer_request,
    node_capabilities,
    node_enable,
    node_exchange,
    node_info,
    node_load,
    node_new_code,
    node_request,
    node_rename,
    node_revoke,
    node_right,
    node_rights,
    node_share,
    node_state,
    node_token_valid,
    node_view,
    CARDS,
)
from .probing import (  # noqa: F401  (re-exported)
    BACKGROUND_PROBES,
    FRESHNESS_S,
    WATCH,
    _sync_done,
    _update_available,
    clear_lists,
    forget_machine,
    probe,
    report_failure,
    states,
    states_without_waiting,
    watch,
)
from .registry import (  # noqa: F401  (re-exported)
    REGISTRY,
    _write_registry,
    add,
    cluster_active,
    find,
    keep_info,
    mac_power,
    normalize_address,
    read,
    remove,
    set_mac,
    view,
    wake_warnings,
)
from .routing import MachineLost, NodeStream, Routing, remote_model, remote_models, route  # noqa: F401  (re-exported)
from .sharing import (  # noqa: F401  (re-exported)
    CLEANED_COPIES,
    MEMORY_LIMIT,
    RE_CONV_ID,
    clean_imported_copies,
    import_memory,
    import_skills,
    remote_conversations,
    request_share,
)
from .state import (  # noqa: F401  (re-exported)
    _WAKES_RESUMED,
    ANSWERED,
    CHAT_KEYS,
    CODE_TTL_S,
    CODES,
    CONVERSATIONS,
    HAS_ANSWERED,
    INFO_RUNNING,
    LAST_STATE,
    LOCK,
    MAX_CODES,
    NODE_INFO,
    ON_CHECK_S,
    ON_SINCE,
    POWERED_ON,
    PROBE_INFO_WAIT_S,
    PROBE_TIMEOUT_S,
    PROBE_TTL_S,
    PROBES,
    RE_ID,
    RE_MAC,
    REMOTE_CAPABILITIES,
    REMOTE_UPDATE,
    REMOTES,
    SHUTDOWN,
    SHUTDOWN_TIMEOUT_S,
    STABLE_ANSWER_S,
    STATES,
    SYNC,
    SYNC_TIMEOUT_S,
    UPDATE_TIMEOUT_S,
    WAITING_PROBE_TTL_S,
    WAKE_FAILED,
    WAKE_PROBE_TIMEOUT_S,
    WAKING,
    MachineError,
    MachineRefused,
    MachineUnreachable,
    UnknownMachine,
    _read,
    _write,
    folder,
    log_event,
    read_log,
)
from .waking import _host_on, _save_wakes, wake  # noqa: F401  (re-exported)
