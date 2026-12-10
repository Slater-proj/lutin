"""llama.cpp (`llama-server`) and the external OpenAI-compatible servers (LM Studio, vLLM, Strata...).

`LlamaCppEngine` also looks after the server itself, as long as it is given no address:
  - installing it: it downloads the official program (the binaries the llama.cpp project publishes on GitHub) that fits
    the machine (CUDA for an NVIDIA card, Vulkan for other cards, the processor otherwise, Metal on a Mac) and keeps it in
    Lutin's data folder (nothing is installed elsewhere, no administrator rights);
  - starting and stopping it: one server per model, started on demand with the chosen model (and restarted when the model
    changes);
  - its models: .gguf files kept in a folder; Lutin searches Hugging Face for them, downloads and deletes them.
With an address (llama-server started apart, for example in another container), Lutin connects to it and manages nothing.
`ExternalEngine` is the same idea for any other OpenAI-compatible server: an address and, when needed, a key.

The package re-exports every name importers and tests use, so `lutin.llamacpp_engine.<name>` keeps working. A test that
replaces a function used inside the package patches the submodule that calls it (`command_line.server_help`,
`common._system`, `settings.engines_installed_by_lutin`): a patch on the package would not reach it.
"""

# Tests reach these standard modules through the package (`mock.patch.object(llamacpp_engine.subprocess, "Popen", ...)`).
import os  # noqa: F401
import shutil  # noqa: F401
import subprocess  # noqa: F401
import time  # noqa: F401
import urllib.request  # noqa: F401

from ..engine_replace import free_process, replace_folder
from ..openai_engine import OpenAIEngine
from . import command_line, common, config_file, external, install, llamacpp, managed_servers, model_files, settings
from .command_line import (
    HELP_CACHE,
    compressed_cache,
    ngram_speculation,
    is_embedding,
    machine_settings,
    preset_text,
    ram_cache_mb,
    server_help,
    without_fit,
    without_projector,
)
from .common import (
    API_HF,
    API_RELEASES,
    API_VERSION,
    DEBIAN_PACKAGES,
    DEFAULT_CTX,
    DEFAULT_MAX_MODELS,
    DEFAULT_PORT,
    EMBEDDING_WORDS,
    RE_FILE,
    RE_PRESET_NAME,
    RE_REPO,
    RE_SHARD,
    RE_VERSION,
    ROUTER,
    SERVER,
    SHARED_CACHE,
    STARTUP_MAX_S,
    EngineError,
    _http_json,  # noqa: F401  (used by docker_engines and the tests)
    _system,  # noqa: F401  (used by the tests)
    free_space,
    library_help,
)
from .config_file import (
    CONFIG_ATTEMPTS,
    CONFIG_LOCK,
    LEGACY_KEYS,
    configure,
    forget_old_server,
    normalize_address,
    old_server,
    read_config,
    section,
    section_to_write,
    validate_folder,
    write_config,
)
from .external import ColibriEngine, ExLlamaV3Engine, ExternalEngine, LMStudioEngine, ManagedServerEngine
from .install import auto_variant, choose_files, expected_names, extract, find_server_in
from .llamacpp import LlamaCppEngine
from .settings import (
    apply_settings,
    configure_advanced,
    configure_server,
    engines_folder_view,
    engines_installed_by_lutin,
    set_engines_folder,
    set_folder,
    set_models_folder,
    settings_view,
)

__all__ = [
    "API_HF",
    "API_RELEASES",
    "API_VERSION",
    "CONFIG_ATTEMPTS",
    "CONFIG_LOCK",
    "DEBIAN_PACKAGES",
    "DEFAULT_CTX",
    "DEFAULT_MAX_MODELS",
    "DEFAULT_PORT",
    "EMBEDDING_WORDS",
    "HELP_CACHE",
    "LEGACY_KEYS",
    "RE_FILE",
    "RE_PRESET_NAME",
    "RE_REPO",
    "RE_SHARD",
    "RE_VERSION",
    "ROUTER",
    "SERVER",
    "SHARED_CACHE",
    "STARTUP_MAX_S",
    "ColibriEngine",
    "EngineError",
    "ExLlamaV3Engine",
    "ExternalEngine",
    "LMStudioEngine",
    "LlamaCppEngine",
    "ManagedServerEngine",
    "OpenAIEngine",
    "apply_settings",
    "auto_variant",
    "choose_files",
    "command_line",
    "common",
    "compressed_cache",
    "config_file",
    "configure",
    "configure_advanced",
    "configure_server",
    "engines_folder_view",
    "engines_installed_by_lutin",
    "expected_names",
    "external",
    "extract",
    "find_server_in",
    "forget_old_server",
    "free_process",
    "free_space",
    "install",
    "is_embedding",
    "library_help",
    "llamacpp",
    "machine_settings",
    "managed_servers",
    "model_files",
    "ngram_speculation",
    "normalize_address",
    "old_server",
    "preset_text",
    "ram_cache_mb",
    "read_config",
    "replace_folder",
    "section",
    "section_to_write",
    "server_help",
    "set_engines_folder",
    "set_folder",
    "set_models_folder",
    "settings",
    "settings_view",
    "validate_folder",
    "without_fit",
    "without_projector",
    "write_config",
]
