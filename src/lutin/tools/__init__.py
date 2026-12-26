"""The agent's tools: list, read, search, write, edit, run a command, the images add-on, and the approvals asked of
the user.

One submodule per family of tools; this package re-exports their names so `lutin.tools.<name>` (and `core`, which
re-exports them for `_m.<name>`) keep working. A function reads the names it calls from its own submodule: patch a name
in the submodule that uses it (for example `tools.process.start_process`, which `commands.run_tool` calls through
`process`).

Import order: `core` imports this package part-way through its own loading, and every submodule reads `core` as `_m`
at call time. Import `lutin.core` before `lutin.tools`.
"""

from .approvals import DIFF_LIMIT, PendingApproval, answer_pending, counted_difference, difference, pending_for, refusal
from .backups import (
    BACKUP_DAYS,
    PURGE,
    back_up,
    clean_orphans,
    file_sha,
    folder_bytes,
    purge_backups,
    purge_data,
    record_after,
)
from .commands import (
    RE_OUTSIDE_PROJECT,
    RE_UNC,
    build_outside_project,
    read_plan,
    repair_unc,
    run_tool,
    safe_read_command,
)
from .definitions import TOOLS
from .editing import edit_many_tool, edit_tool, line_positions, nearby_passage, replace_once
from .image_tool import install_module_tool, state_tool, tool_token
from .paths import path_hint, rel, safe_path
from .process import BOUNDED_OUTPUT, Buffer, kill_tree, read_stream, start_process
from .reading import formats_reminder, list_tool, read_many_tool, read_tool
from .search import BINARY_EXTENSIONS, search_tool, symbols_tool, walk_files
from .syntax_check import CHECK_DONE, check_js, check_syntax
from .windows_job import limit_process_memory
from .writing import DOCUMENT_TEXTS, document_tool, read_exact, write_and_check, write_exact, write_tool

__all__ = [
    "BACKUP_DAYS",
    "BINARY_EXTENSIONS",
    "BOUNDED_OUTPUT",
    "CHECK_DONE",
    "DIFF_LIMIT",
    "DOCUMENT_TEXTS",
    "PURGE",
    "RE_OUTSIDE_PROJECT",
    "RE_UNC",
    "TOOLS",
    "Buffer",
    "PendingApproval",
    "answer_pending",
    "back_up",
    "build_outside_project",
    "check_js",
    "check_syntax",
    "clean_orphans",
    "counted_difference",
    "difference",
    "document_tool",
    "edit_many_tool",
    "edit_tool",
    "file_sha",
    "folder_bytes",
    "formats_reminder",
    "install_module_tool",
    "kill_tree",
    "limit_process_memory",
    "line_positions",
    "list_tool",
    "nearby_passage",
    "path_hint",
    "pending_for",
    "purge_backups",
    "purge_data",
    "read_exact",
    "read_many_tool",
    "read_plan",
    "read_stream",
    "read_tool",
    "record_after",
    "refusal",
    "rel",
    "repair_unc",
    "replace_once",
    "run_tool",
    "safe_path",
    "safe_read_command",
    "search_tool",
    "start_process",
    "state_tool",
    "symbols_tool",
    "tool_token",
    "walk_files",
    "write_and_check",
    "write_exact",
    "write_tool",
]
