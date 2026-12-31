"""The failure taxonomy (V2 RUNTIME-011): every error Lutin meets belongs to one category, and each category has one
handling strategy.

The fourteen categories of the requirement, under English identifiers (they are stored in the `category` field of the
event envelope, ADR 0027, and in the traces):

- `transport`: the other side cannot be reached (connection refused, reset, name not found, TLS);
- `provider`: the engine or the remote service answered with an error (HTTP 5xx, a crash, an error inside its stream);
- `model`: the model's output is unusable (empty answer, malformed tool call, text in a loop, template without tools);
- `tool`: a tool failed for a reason the model can read and work around;
- `validation`: a request or arguments that are malformed or do not fit (bad JSON, unknown field, wrong value);
- `permission`: someone with the authority said no: the person refused, the mode or the plan step does not allow it,
  the system denies the access;
- `security`: a safety control refused (command safety, a path outside the project, the outbound guard, offline mode);
- `timeout`: no answer within the allowed time;
- `cancel`: the person stopped it (Stop, a closed page, a cancelled wait);
- `persistence`: the store or the disk could not keep something (a locked database, a full disk, a failed write);
- `context_overflow`: the conversation no longer fits in the model's window;
- `rate_limit`: too many requests or turns at once (HTTP 429, a full queue, a busy machine);
- `dependency`: something Lutin needs is missing (a program, a module, a model, an engine, memory);
- `internal`: a fault of Lutin itself (an unexpected exception).

`STRATEGIES` says, per category, whether Lutin tries again (`retry`), what the person sees (`person`) and what the
model sees (`model`). `classify` gives the category of an exception, an HTTP status or an error code; the table of
every exception class Lutin defines (`BY_CLASS`) is checked against the code by `tests/test_failures.py`, so a new
exception class must be given its category.

This module imports nothing of Lutin: the events, the core and the engines read it.
"""

import errno
from dataclasses import dataclass

TRANSPORT = "transport"
PROVIDER = "provider"
MODEL = "model"
TOOL = "tool"
VALIDATION = "validation"
PERMISSION = "permission"
SECURITY = "security"
TIMEOUT = "timeout"
CANCEL = "cancel"
PERSISTENCE = "persistence"
CONTEXT_OVERFLOW = "context_overflow"
RATE_LIMIT = "rate_limit"
DEPENDENCY = "dependency"
INTERNAL = "internal"
CATEGORIES = (
    TRANSPORT,
    PROVIDER,
    MODEL,
    TOOL,
    VALIDATION,
    PERMISSION,
    SECURITY,
    TIMEOUT,
    CANCEL,
    PERSISTENCE,
    CONTEXT_OVERFLOW,
    RATE_LIMIT,
    DEPENDENCY,
    INTERNAL,
)

# What Lutin does again by itself:
NEVER = "never"  # nothing: the person or the model decides
BACKOFF = "backoff"  # the same request, after a pause that grows, a bounded number of times, and only if nothing acted
CHANGED = "changed"  # another attempt with something changed (a reminder, less context, without tools, another model)


@dataclass(frozen=True)
class Strategy:
    retry: str
    person: str
    model: str


STRATEGIES = {
    TRANSPORT: Strategy(
        BACKOFF,
        "the engine or the service does not answer, with its name and how to start it",
        "nothing: the step ends; a tool that needed the network returns the error as its result",
    ),
    PROVIDER: Strategy(
        CHANGED,
        "the engine's own message; after a crash, a pause and an attempt with less context",
        "nothing until the step is redone; then the same request, maybe with less context",
    ),
    MODEL: Strategy(
        CHANGED,
        "a notice of the new attempt, then what to change (another model, a shorter request)",
        "a reminder of what was wrong with its last answer, and the request again",
    ),
    TOOL: Strategy(
        NEVER,
        "the tool's result, which says what failed",
        "the result « Erreur : … », to fix the call or try another way",
    ),
    VALIDATION: Strategy(
        NEVER,
        "what is wrong with the request (the API answers invalid_request)",
        "what is wrong with the arguments, to fix them",
    ),
    PERMISSION: Strategy(
        NEVER,
        "that it was refused, and by whom",
        "that it was refused and must not be asked again as it is",
    ),
    SECURITY: Strategy(
        NEVER,
        "what the control refused and why; it is never bypassed",
        "that it was refused, without the way around it",
    ),
    TIMEOUT: Strategy(
        NEVER,
        "how long it waited; the request is kept",
        "the result of a tool that ran out of time, with what it wrote so far",
    ),
    CANCEL: Strategy(
        NEVER,
        "« Arrêté », and that what was done is kept",
        "« Interrompu par l'utilisateur. » for the calls that did not run",
    ),
    PERSISTENCE: Strategy(
        NEVER,
        "what could not be saved and where the log is; nothing already kept is touched",
        "nothing",
    ),
    CONTEXT_OVERFLOW: Strategy(
        CHANGED,
        "that the window is full, and to compact or open a new conversation",
        "the request again with the oldest results shortened",
    ),
    RATE_LIMIT: Strategy(
        BACKOFF,
        "that it waits (with the time asked by the server) or that it is busy",
        "nothing",
    ),
    DEPENDENCY: Strategy(
        NEVER,
        "what is missing and how to install or start it",
        "the result naming what is missing, so that it uses another way",
    ),
    INTERNAL: Strategy(
        NEVER,
        "« Erreur inattendue » with the detail in the log; the request is kept",
        "« Erreur inattendue : … » as the tool's result",
    ),
}

# The model call reads an engine error into a kind (agent/model_call._error_kind): its category.
ENGINE_KINDS = {
    "gabarit": MODEL,
    "repetition": MODEL,
    "outil": MODEL,
    "contexte": CONTEXT_OVERFLOW,
    "plantage": PROVIDER,
}

# Every exception class Lutin defines, by `module.QualName`. `tests/test_failures.py` reads the code and fails on a
# class missing here, or on a name here that no longer exists.
BY_CLASS = {
    "lutin.addons.AddonError": DEPENDENCY,
    "lutin.agent.long_reading.Stopped": CANCEL,
    "lutin.agent.models._Stopped": CANCEL,  # the person stopped a model download (DELETE /models/downloads/{name})
    "lutin.api_v1.routing.ApiError": VALIDATION,  # by its status and code: see `_by_code`
    "lutin.backup.BackupError": PERSISTENCE,
    "lutin.client.ClientError": TRANSPORT,
    "lutin.core.ToolError": TOOL,  # or the `category` given where it is raised
    "lutin.core.TurnStopped": CANCEL,
    "lutin.engines.TaskCancelled": CANCEL,
    "lutin.cut_calls.Cut": CANCEL,  # whoever asked an engine has hung up (ADR 0054)
    "lutin.engine_catalog.CatalogueError": SECURITY,  # malformed or badly signed: refused
    "lutin.engine_replace.ReplacementError": PERSISTENCE,
    "lutin.engines.StartFailed": DEPENDENCY,
    "lutin.model_limits._Stopped": CANCEL,  # the person ended the measure
    "lutin.external_agents.Refused": VALIDATION,  # its program, its key or the permission of the project is missing
    "lutin.machines.routing.MachineLost": TRANSPORT,  # a paired machine did not answer and nothing replaced it (team mode)
    "lutin.team_helpers.Refused": VALIDATION,  # said to the agent that asked for help, never to the person
    "lutin.team.TeamError": VALIDATION,  # `code`: team_mode_off, invalid_plan, plan_refused, wrong_phase, team_running...
    "lutin.ephemeral.EphemeralError": PERMISSION,  # `code` not_found: validation
    "lutin.docker_workspace.DockerError": DEPENDENCY,
    "lutin.gguf_header._Damaged": VALIDATION,  # internal: a damaged GGUF header, caught where it is raised (gives {})
    "lutin.forms.AnswerError": VALIDATION,  # answers that do not fit the waiting form (400)
    "lutin.optional_engines.OptionalError": DEPENDENCY,  # the engine, its model or the room for a conversion is missing
    "lutin.llamacpp_tuning.TuningError": DEPENDENCY,  # the search cannot run here (external server, router, old llama-server, not an experts model)
    "lutin.health._Information": DEPENDENCY,  # an optional tool absent or off (git): shown as information, never as a failure  # Docker missing, stopped, refused, or no image
    "lutin.memory_doctor.BackupFailed": PERSISTENCE,
    "lutin.cron.CronError": VALIDATION,
    "lutin.skill_draft.DraftError": VALIDATION,
    "lutin.page_player.PlayerError": DEPENDENCY,  # the browser that plays a page: missing, or closed
    "lutin.trajectory.ConsentRequired": PERMISSION,
    "lutin.trajectory.Refused": SECURITY,
    "lutin.followed_jobs.JobError": VALIDATION,
    "lutin.heartbeats.HeartbeatError": VALIDATION,  # by its code: see `ERROR_CODES` (`tasks_not_migrated` is persistence)
    "lutin.providers.budget.Exceeded": PERMISSION,  # the person sets the budget: asking again changes nothing
    "lutin.gate.Refused": SECURITY,  # the outbound gate: strict offline mode, or what the project lets leave
    "lutin.goals.JudgeError": MODEL,  # the judge gave nothing usable: the verdict is NEEDS_REVIEW, never success
    "lutin.llamacpp_engine.common.EngineError": DEPENDENCY,
    "lutin.llamacpp_engine.start_failure.StartError": DEPENDENCY,
    "lutin.machines.state.UnknownMachine": VALIDATION,
    "lutin.machines.state.MachineRefused": PERMISSION,
    "lutin.machines.state.MachineUnreachable": TRANSPORT,
    "lutin.machines.state.MachineError": PROVIDER,
    "lutin.managed_models.NotChosen": VALIDATION,
    "lutin.mcp.McpError": TRANSPORT,  # or the `category` given where it is raised
    "lutin.mcp_servers.acestep.Failure": PROVIDER,
    "lutin.mcp_servers.comfyui.Unreachable": TRANSPORT,
    "lutin.message_rules.RuleError": VALIDATION,
    "lutin.migrate.MigrationError": PERSISTENCE,
    "lutin.model_catalog.CatalogError": VALIDATION,
    "lutin.model_sources.Unsupported": DEPENDENCY,
    "lutin.conversation_import.ImportRefused": VALIDATION,  # an export that holds no conversation of a known shape
    "lutin.net_guard.ForbiddenAddress": SECURITY,
    "lutin.net_guard.UnknownHost": TRANSPORT,
    "lutin.net_guard.TooManyRedirections": SECURITY,
    "lutin.offline.OfflineError": SECURITY,
    "lutin.otlp_export.Refused": SECURITY,  # the export is not allowed now (by its code: off, offline, address)
    "lutin.openai_endpoint.Refused": VALIDATION,  # a request to the OpenAI-compatible endpoint, refused in OpenAI's shape
    "lutin.server.openai_api._CallerGone": CANCEL,  # the caller of the endpoint closed its connection
    "lutin.disk_room.NoRoom": DEPENDENCY,  # the disk cannot hold the download: the message says what is missing
    "lutin.ollama_client.OllamaError": DEPENDENCY,
    "lutin.ollama_client._Changed": TRANSPORT,  # internal: caught by download_file, which starts the file again
    "lutin.ollama_registry.RegistryError": PROVIDER,
    "lutin.qr.TooLong": VALIDATION,
    "lutin.recipes.RecipeError": VALIDATION,
    "lutin.schema_migrations.Refused": PERSISTENCE,
    "lutin.speech.NothingHears": DEPENDENCY,  # no model of this machine hears: the page says what to install
    "lutin.speech.NeedsWav": VALIDATION,  # the page converts the recording and sends it again
    "lutin.sealed_store.Locked": PERMISSION,
    "lutin.sealed_store.SealedError": PERSISTENCE,
    "lutin.workflows.WorkflowError": VALIDATION,  # by its code: `invalid_workflow`, `not_found`, `not_ready`
    "lutin.task_board.BoardError": VALIDATION,  # by its code: `claimed`, `not_ready`, `lost_claim`, `not_independent`
    "lutin.task_tree.TreeError": VALIDATION,  # by its code: see `ERROR_CODES` (`tasks_not_migrated` is persistence)
    "lutin.snapshots.SnapshotError": VALIDATION,  # `code` refused: a folder not allowed, answered `path_refused`
    "lutin.text_extraction.ExtractionError": VALIDATION,
    "lutin.text_extraction.Suspect": SECURITY,  # a document that decompresses into too much: everything stops
    "lutin.tools.commands._Followed": TOOL,  # not a failure: the command became a followed job (never shown as one)
    "lutin.prepare.Failed": DEPENDENCY,  # the engine or a download, at the first launch: the step says why
    "lutin.prepare._Stopped": CANCEL,
    "lutin.creations.CreationError": VALIDATION,  # by its code: see `ERROR_CODES`
    "lutin.research.ResearchError": VALIDATION,  # by its code: see `ERROR_CODES`
    "lutin.research._Stopped": CANCEL,
    "lutin.research._GiveWay": CANCEL,  # not a failure: the person talks first, the step is asked again
    "lutin.folder_files.FolderFileError": VALIDATION,  # `code`: `not_found`, `exists`, `changed`, `not_text`
    "lutin.trash.TrashError": VALIDATION,  # `code` refused: a path that leaves its folder, answered `path_refused`
    "lutin.turn_runner.TurnRefused": RATE_LIMIT,  # by its code: see `_by_code`
    "lutin.updates.VerificationError": SECURITY,
    "lutin.workspaces.WorkError": VALIDATION,
}

# The errors of Python and of the standard library, from the most precise to the most general (the first class of the
# exception's MRO found here wins).
BUILTIN = {
    "subprocess.TimeoutExpired": TIMEOUT,
    "subprocess.CalledProcessError": TOOL,
    "concurrent.futures._base.CancelledError": CANCEL,
    "asyncio.exceptions.CancelledError": CANCEL,
    "json.decoder.JSONDecodeError": VALIDATION,
    "sqlite3.Error": PERSISTENCE,
    "ssl.SSLError": TRANSPORT,
    "socket.gaierror": TRANSPORT,
    "builtins.TimeoutError": TIMEOUT,
    "builtins.ConnectionError": TRANSPORT,  # refused, reset, aborted, broken pipe
    "builtins.FileNotFoundError": DEPENDENCY,
    "builtins.PermissionError": PERMISSION,
    "builtins.IsADirectoryError": VALIDATION,
    "builtins.NotADirectoryError": VALIDATION,
    "builtins.FileExistsError": VALIDATION,
    "builtins.InterruptedError": CANCEL,
    "builtins.ChildProcessError": TOOL,
    "builtins.ProcessLookupError": TOOL,
    "builtins.BlockingIOError": PERSISTENCE,
    "builtins.OSError": PERSISTENCE,  # another input/output error: the disk, a file in use
    "builtins.UnicodeError": VALIDATION,
    "builtins.ValueError": VALIDATION,
    "builtins.ImportError": DEPENDENCY,
    "builtins.MemoryError": DEPENDENCY,
    "builtins.KeyboardInterrupt": CANCEL,
}
# HTTP statuses (a server's answer: an engine, a connector, the other machine).
HTTP = {
    400: PROVIDER,  # the server refused the request as it was written (an engine: a template, an option)
    401: PERMISSION,
    403: PERMISSION,
    404: DEPENDENCY,  # the model or the route is not there
    408: TIMEOUT,
    409: VALIDATION,
    413: CONTEXT_OVERFLOW,
    422: VALIDATION,
    429: RATE_LIMIT,
    504: TIMEOUT,
}
# The error codes of Lutin's own answers: `/api/v1` (`ApiError`) and the seats of turns (`TurnRefused`).
# `tests/test_failures.py` reads every code the code writes and fails on one missing here.
ERROR_CODES = {
    "budget_unreadable": PERSISTENCE,
    "invalid_request": VALIDATION,
    "invalid_workflow": VALIDATION,
    "invalid_permission": VALIDATION,  # a project permission naming a pattern, a chain or a hardline command
    "invalid_secret": VALIDATION,  # a secret name or value refused (ADR 0046)
    "invalid_password": VALIDATION,  # the password of the encrypted store (ADR 0061)
    "store_open": VALIDATION,
    "migrate_first": VALIDATION,
    "invalid_batch": VALIDATION,  # a batch for scripts whose inputs, output or rhythm are refused
    "claimed": VALIDATION,  # a card of the task board that another worker holds
    "not_ready": VALIDATION,
    "no_space": PERSISTENCE,  # the disk is too full for the models chosen at the first launch
    "lost_claim": VALIDATION,  # the board took the card back: the worker's token is worth nothing
    "not_independent": VALIDATION,  # a review made by the worker who did the work
    "invalid_json": VALIDATION,
    "too_large": VALIDATION,
    "bad_files": VALIDATION,
    "bad_source": VALIDATION,
    "not_found": VALIDATION,
    "job_not_found": VALIDATION,
    "consent_required": PERMISSION,
    "skill_changed": SECURITY,  # a third-party skill changed since its analysis: validation refused
    "method_not_allowed": VALIDATION,
    "exists": VALIDATION,
    "online_only": VALIDATION,  # the person chose « only online » and no online model can answer
    "changed": VALIDATION,  # a creation has a newer version than the one the change was made from
    "wrong_state": VALIDATION,  # a research that is no longer where the page thought
    "write_failed": PERSISTENCE,
    "empty": MODEL,  # the model proposed nothing for a passage
    "conflict": VALIDATION,
    "stale": VALIDATION,
    "unknown_project": VALIDATION,
    "forced": VALIDATION,
    "confirmation_required": VALIDATION,
    "no_plan": VALIDATION,
    "no_form": VALIDATION,
    "no_pending_choice": VALIDATION,
    "workspace_conflict": VALIDATION,
    "git_init_refused": VALIDATION,  # git init in a folder it must not touch (home, a root, Lutin's data) or already a repository
    "not_text": VALIDATION,
    "path_refused": SECURITY,  # a path that leaves its folder (a link or a junction on the way, `..`): never followed
    "cannot_open": DEPENDENCY,
    "local_only": SECURITY,
    "offline": SECURITY,
    "page_token": SECURITY,
    "configurator": PERMISSION,
    "no_session": PERMISSION,
    "wrong_password": PERMISSION,
    "store_closed": PERMISSION,
    "unreachable": TRANSPORT,
    "engine_start_failed": DEPENDENCY,  # why, and what to do, are in its details
    "engine_unreachable": TRANSPORT,
    "engine_failed": PROVIDER,
    "directory_failed": PROVIDER,
    "machine_error": PROVIDER,
    "busy": RATE_LIMIT,
    "turn_running": RATE_LIMIT,
    "too_many_turns": RATE_LIMIT,
    "queue_full": RATE_LIMIT,
    "task_running": RATE_LIMIT,
    "update_running": RATE_LIMIT,
    "cancelled": CANCEL,
    "not_available": DEPENDENCY,
    "nothing_hears": DEPENDENCY,
    "needs_wav": VALIDATION,
    "not_supported": DEPENDENCY,
    "not_possible": DEPENDENCY,
    "action_impossible": DEPENDENCY,
    "in_docker": DEPENDENCY,
    "not_chosen": VALIDATION,
    "not_lending": PERMISSION,
    "migration_refused": PERSISTENCE,
    "not_written": PERSISTENCE,
    "backup_failed": PERSISTENCE,
    "confirmation_needed": VALIDATION,
    "nothing_to_undo": VALIDATION,
    "cannot_restart": DEPENDENCY,
    "model_missing": DEPENDENCY,
    "engine_unavailable": TRANSPORT,
    "machine_unreachable": TRANSPORT,
    "machine_refused": PERMISSION,
    "read_only_device": PERMISSION,
    "memory_not_migrated": PERSISTENCE,  # the store is not migrated yet: the data stays where it was
    "projects_not_migrated": PERSISTENCE,
    "proposals_not_migrated": PERSISTENCE,
    "tasks_not_migrated": PERSISTENCE,
    # the map of a project (ADR 0038): its tables (M-7) are not there yet; the map is off
    "map_not_migrated": PERSISTENCE,
    "map_off": PERMISSION,  # the task table (M-3) is not there yet: nothing is written
    # team mode (ADR 0028): the switch is off, a plan that is not valid or that the rules refuse, a step that does not fit the
    # phase of the run, a run already going
    "team_mode_off": PERMISSION,
    "invalid_plan": VALIDATION,
    "plan_refused": PERMISSION,
    "wrong_phase": VALIDATION,
    "team_running": RATE_LIMIT,
    "transition_refused": VALIDATION,  # the transition table does not allow it (task tree, goals)
    "dependency_not_met": VALIDATION,
    "children_unfinished": VALIDATION,
    "skill_versions_not_migrated": PERSISTENCE,
    # the OTLP export (OBS-006): off, strict offline mode, an address that is not usable, a collector that does not answer
    "otlp_off": PERMISSION,
    "otlp_offline": SECURITY,
    "otlp_bad_endpoint": VALIDATION,
    "otlp_remote_not_allowed": SECURITY,
    "otlp_unreachable": TRANSPORT,
    "internal": INTERNAL,
    "turn_failed": INTERNAL,  # the v1 form of an error event: its category is the event's
}


def _name(cls):
    return f"{cls.__module__}.{cls.__qualname__}"


def _by_status(status):
    if status in HTTP:
        return HTTP[status]
    return PROVIDER if 400 <= status < 600 else None


def classify(error):
    """The category of an error: an exception, an HTTP status (int) or an error code (str). Always one of CATEGORIES.

    In order: a `category` the raiser gave; the code or the status the error carries; the cause of a URL error or of a
    wrapper; the class (`BY_CLASS`, then `BUILTIN` along the MRO); `internal` for anything else.
    """
    if isinstance(error, bool):
        return INTERNAL
    if isinstance(error, int):
        return _by_status(error) or INTERNAL
    if isinstance(error, str):
        return error if error in CATEGORIES else ERROR_CODES.get(error, INTERNAL)
    if not isinstance(error, BaseException):
        return INTERNAL
    given = getattr(error, "category", None)
    if isinstance(given, str) and given in CATEGORIES:
        return given
    code = getattr(error, "code", None)
    if isinstance(code, str):
        # Lutin's own error (an API answer, a refused seat): its code, else its class below.
        if code in ERROR_CODES:
            return ERROR_CODES[code]
    elif isinstance(code, int) and not isinstance(code, bool) and 100 <= code < 600:
        # urllib's HTTPError: a server's answer
        found = _by_status(code)
        if found:
            return found
    # urllib's URLError: the reason says what happened (a refused connection, a timeout, the offline guard)
    reason = getattr(error, "reason", None)
    if isinstance(reason, BaseException) and _name(type(error)) == "urllib.error.URLError":
        return classify(reason)
    if _name(type(error)) == "urllib.error.URLError":
        return TRANSPORT
    if isinstance(error, OSError) and error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
        return PERSISTENCE
    for cls in type(error).__mro__:
        name = _name(cls)
        if name in BY_CLASS:
            return BY_CLASS[name]
        if name in BUILTIN:
            return BUILTIN[name]
    return INTERNAL


def strategy(category):
    """The handling strategy of a category (that of `internal` for an unknown one)."""
    return STRATEGIES.get(category, STRATEGIES[INTERNAL])


def event_category(event):
    """The category an event carries into its envelope: the one its emitter gave (`category`), `internal` for an error
    event that gave none, else "" (an event that is not a failure)."""
    given = event.get("category") if isinstance(event, dict) else None
    if isinstance(given, str) and given in CATEGORIES:
        return given
    if isinstance(event, dict) and (given or event.get("type") == "erreur"):
        return INTERNAL
    return ""
