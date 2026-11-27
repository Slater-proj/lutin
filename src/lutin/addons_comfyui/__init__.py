"""Live part of the ComfyUI add-on.

It detects ComfyUI, lists the installed models, and drives it (generates an image, a video or a sound) when the language
model asks.

The package re-exports every name importers and tests use, so `lutin.addons_comfyui.<name>` keeps working. A test that
replaces a function or a constant used inside the package patches the submodule that reads it
(`addons_comfyui.folder.find_folder`, `addons_comfyui.process.TIMEOUT_STARTUP`): a patch on the package would not reach it.
"""

# Tests reach these standard modules through the package (`addons_comfyui.subprocess.Popen`, `addons_comfyui.time.sleep`).
import shutil  # noqa: F401
import subprocess  # noqa: F401
import time  # noqa: F401

from . import common, detection, download, folder, generate, models, panel, process  # noqa: F401
from .common import (
    ALIAS,
    CACHE,
    DEFAULT_TIMEOUT,
    DETECTION,
    DOWNLOAD,
    EXTENSIONS,
    FAMILIES,
    FOLDERS_MODELS,
    HOSTS_DOWNLOAD,
    IDENT,
    KINDS_DOWNLOAD,
    LOCK_DOWNLOAD,
    MAX_SIZE_MODEL,
    NODES,
    RE_MARKER,
    RE_WHOLE_MARKER,
    TYPES,
)
from .folder import (
    candidate_pythons,
    find_folder,
    folder_comfy,
    folder_diagnosis,
    launch_command,
    normalize_folder,
    valid_folder,
)
from .process import (
    PROCESS,
    TIMEOUT_STARTUP,
    ensure_comfyui,
    running,
    stop_comfyui,
)
from .detection import (
    check,
    detect,
)
from .models import (
    FAMILY_LABELS,
    adapt_tool,
    choices,
    engines,
    family_label,
    family_of,
    known_families,
    list_models,
    text_models,
    unusable_models,
    usable_models,
    _scan_folder,
)
from .generate import (
    TRIVIAL_WORDS,
    choose_model,
    detail_error,
    detail_execution,
    fill_workflow,
    generate_tool,
    parameters,
    remaining_markers,
    resources_for,
    _show,
)
from .download import (
    download_host_allowed,
    name_of_file,
    start_download,
)
from .panel import (
    action,
    state,
)


def start():
    """Start the add-on (nothing to run in the background: ComfyUI is driven on demand)."""


def stop():
    """Stop the add-on (nothing to stop: ComfyUI is closed by `stop_comfyui` when Lutin started it)."""


__all__ = [
    "ALIAS",
    "CACHE",
    "DEFAULT_TIMEOUT",
    "DETECTION",
    "DOWNLOAD",
    "EXTENSIONS",
    "FAMILIES",
    "FAMILY_LABELS",
    "FOLDERS_MODELS",
    "HOSTS_DOWNLOAD",
    "IDENT",
    "KINDS_DOWNLOAD",
    "LOCK_DOWNLOAD",
    "MAX_SIZE_MODEL",
    "NODES",
    "PROCESS",
    "RE_MARKER",
    "RE_WHOLE_MARKER",
    "TIMEOUT_STARTUP",
    "TRIVIAL_WORDS",
    "TYPES",
    "_scan_folder",
    "_show",
    "action",
    "adapt_tool",
    "candidate_pythons",
    "check",
    "choices",
    "choose_model",
    "detail_error",
    "detail_execution",
    "detect",
    "download_host_allowed",
    "engines",
    "ensure_comfyui",
    "family_label",
    "family_of",
    "fill_workflow",
    "find_folder",
    "folder_comfy",
    "folder_diagnosis",
    "generate_tool",
    "known_families",
    "launch_command",
    "list_models",
    "name_of_file",
    "normalize_folder",
    "parameters",
    "remaining_markers",
    "resources_for",
    "running",
    "start",
    "start_download",
    "state",
    "stop",
    "stop_comfyui",
    "text_models",
    "unusable_models",
    "usable_models",
    "valid_folder",
]
