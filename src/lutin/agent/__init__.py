"""Talking to the model: the engines (Ollama and the others), requests to the model, the agent loop (tool rounds), the
progress sheet and conversation summaries, titles. The state stays in core (`_m.NAME`).

The package re-exports every public name of its submodules, and the private ones that other modules and tests use, so
`lutin.agent.X` keeps working. Names that tests replace on `lutin.agent` (`current_engine`, `engine_state`,
`local_engine`, `routing_context`, `active_sheet`, `_sheet_size`, `agent_loop`, `ollama_json`, `delete_model`) are read
through the package at call time by the submodules, so such a replacement still reaches every caller.

Submodules:
- `prompts`: reminders, chat templates without tools, system instructions;
- `ollama`: the Ollama engine and its HTTP API;
- `engine`: the registered engines, the chosen engine and its state, side/vision/fallback models, routing;
- `models`: installing, registering and removing models;
- `tool_calls`: the tools a mode offers, tool calls written as text, arguments, one round of calls;
- `context`: the room in the context window, the gauge, trimming a request;
- `scribe`: the progress sheet writer (ADR 0019);
- `summaries`: removing old messages, handover document, titles, rephrased searches;
- `turn`: one conversation turn;
- `model_call`: one request to the model inside the loop;
- `brief`: the text that stands alone for an online model, and the turn that sends it;
- `loop`: the agent loop.
"""

from .. import archive as _archive  # noqa: F401  (tests reach it as agent._archive)
from ..core_proxy import lazy_core as _m  # noqa: F401  (tests reach it as agent._m)  # core imports this module back: see core_proxy
from .prompts import (  # noqa: F401
    EMPTY_REMINDER,
    REPETITION_REMINDER,
    CALL_REMINDER,
    RE_TEMPLATE,
    TEMPLATE_WITHOUT_TOOLS,
    known_templates,
    record_template,
    TEXT_TOOLS_FORMAT,
    text_tools_block,
    flatten_without_tools,
    CONTEXT_SHARE,
    MIN_CONTEXT,
    context_limit,
    system_instructions,
    engine_line,
    plan_block,
)
from .ollama import (  # noqa: F401
    CAPABILITIES,
    ollama_capabilities,
    keep_alive_duration,
    with_keep_alive,
    ollama_json,
    ps_ollama,
    OllamaEngine,
    ollama_state,
    ollama_path,
)
from .engine import (  # noqa: F401
    side_model,
    side_choices,
    near_chat,
    side_chat,
    CARD_WARNED,
    CARD_WARNING_DELAY,
    has_graphics_card,
    _estimate_before_load,
    short_of_video_memory,
    _warn_once,
    vision_model,
    fallback_model,
    capabilities,
    model_ps,
    engine_state,
    local_engine,
    bench_client,
    current_engine,
    RE_OTHER_LOAD_CAUSE,
    RE_VIDEO_MEMORY,
    engine_name,
    routing_context,
    apply_choice,
    route_request,
    step_up,
)
from .models import (  # noqa: F401
    PULLS,
    RE_MODEL_NAME,
    read_model_registry,
    write_model_registry,
    known_models,
    forget_model,
    restore_models,
    install_model,
    stop_or_forget_download,
    delete_model,
)
from .tool_calls import (  # noqa: F401
    WEB_TOOLS,
    INTERNAL_TOOLS,
    mode_tools,
    announce_connector_tools,
    extract_text_calls,
    READS_TOGETHER,
    grouped_reads,
    SINGLE_PARAMETER,
    NEIGHBOUR_NAMES,
    check_arguments,
    normalize_arguments,
    arguments_summary,
    removed_result_line,
    bound_result,
)
from .context import (  # noqa: F401
    REQUEST_SHARE,
    ADDED,
    MAX_SHARE,
    history_room,
    SHEET_START_SHARE,
    active_sheet,
    estimate,
    compute_speed,
    context_gauge,
    effective_window,
    fit_window,
    apply_window,
    CUTS_TOLD,
    TOLD,
    NO_NEW_NOTICE,
    announce_reduction,
    adjust_context,
    overflows,
    PRUNE_THRESHOLD,
    start_block,
    REMINDERS_MARGIN,
    reminders_room,
    what_the_model_sees,
)
from .scribe import (  # noqa: F401
    answer_memory_choice,
    SCRIBE_MESSAGES,
    SCRIBE_MAX_ADDITIONS,
    SCHEMA_SCRIBE,
    SCRIBE_BATCH,
    SCRIBE_MAX_BATCHES,
    SCRIBE_MAX_BATCHES_FORCED,
    unread_messages,
    scribe,
    SCRIBES,
    SCRIBE_LOCK,
    _keep_batch,
    cancel_scribe,
    wait_scribe,
    start_scribe,
    _scribe_call,
    REPLACED_LINES,
)
from .summaries import (  # noqa: F401
    rephrase_search,
    handover_document,
    proposed_title,
    translate_text,
    MAX_START,
    keep_start,
    FULL_THRESHOLD,
    REAL_FULL_THRESHOLD,
    KEPT_SHARE,
    SHARE_AFTER_REMOVAL,
    FULL_MARGIN,
    _sheet_size,
    prune,
    compact_conversation,
)
from .turn import (  # noqa: F401
    timestamp,
    turn,
)
from .model_call import (  # noqa: F401
    RE_MALFORMED_CALL,
    RE_REPETITION,
    RE_CRASH,
    RE_CONTEXT,
    _call_model,
)
from .loop import (  # noqa: F401
    _prepare_loop,
    agent_loop,
)
