"""`/api/v1`: the versioned English API (docs/modernization/API_V1.md).

A second door to the same state: a route translates names at the boundary and calls the functions the French routes
call. Three rules are applied here, once, for every route:

- the right a route asks is DECLARED in the table and checked by the dispatcher before the handler runs (never inside
  the handler);
- an error always carries a code for programs and a message for people: {"error": {"code": "...", "message": "..."}};
- a status code means one thing (401 no session, 403 a session without the right, 404 unknown, 405 wrong method, 409
  conflict with a running turn).

The request handler of `lutin.server` owns the connection and the security checks (Host, Origin, session, page token):
this module asks it, it never re-implements them. A machine leading a conversation through the relay cannot reach these
routes: the relay only lets a closed list of French routes through.

The package: `routing` holds what every route shares (the table, the rights, the errors, the body, the dispatcher),
`events` the answer stream under its v1 names, and one submodule per domain declares its routes with `@route`. Importing
the package imports every submodule, which fills the route table. Every public name of the submodules is re-exported
here, so `lutin.api_v1.<name>` keeps working; a test that replaces a name aims at the submodule that reads it
(`api_v1.first_run.SPEED`), since a function reads the names of its own module.
"""

from .routing import *  # noqa: F403
from .events import *  # noqa: F403
from .configuration import *  # noqa: F403
from .local_models import *  # noqa: F403
from .machines import *  # noqa: F403
from .remote import *  # noqa: F403
from .engine_tuning import *  # noqa: F403
from .model_files import *  # noqa: F403
from .optional_engines import *  # noqa: F403
from .engine_control import *  # noqa: F403
from .first_run import *  # noqa: F403
from .access_control import *  # noqa: F403
from .project_folders import *  # noqa: F403
from .project_maps import *  # noqa: F403
from .project_permissions import *  # noqa: F403
from .sources import *  # noqa: F403
from .creations import *  # noqa: F403
from .research import *  # noqa: F403
from .automation import *  # noqa: F403
from .extensions import *  # noqa: F403
from .skill_library import *  # noqa: F403
from .chat import *  # noqa: F403
from .prompts import *  # noqa: F403
from .styles import *  # noqa: F403
from .page_layout import *  # noqa: F403
from .lutin_version import *  # noqa: F403
from .system_health import *  # noqa: F403
from .files import *  # noqa: F403
from .folder_files import *  # noqa: F403
from .dictation import *  # noqa: F403
from .turns import *  # noqa: F403
from .data_migrations import *  # noqa: F403
from .observability import *  # noqa: F403
from .memories import *  # noqa: F403
from .memory_health import *  # noqa: F403
from .proposals import *  # noqa: F403
from .learning import *  # noqa: F403
from .recipes import *  # noqa: F403
from .timeline import *  # noqa: F403
from .ephemeral import *  # noqa: F403
from .docker_workspaces import *  # noqa: F403
from .followed_jobs import *  # noqa: F403
from .task_tree import *  # noqa: F403
from .goals import *  # noqa: F403
from .heartbeats import *  # noqa: F403
from .trash import *  # noqa: F403
from .snapshots import *  # noqa: F403
from .secret_vault import *  # noqa: F403
from .openai_endpoint import *  # noqa: F403
from .outbound import *  # noqa: F403
from .online import *  # noqa: F403
from .team import *  # noqa: F403
from .board import *  # noqa: F403
from .workflows import *  # noqa: F403
from .openapi import *  # noqa: F403

# The private names other modules and tests read through the package (a star import leaves them out).
from .engine_control import _engine_updates as _engine_updates
from .first_run import _has_history as _has_history
from .first_run import _setup_path as _setup_path
from .first_run import _speed_level as _speed_level
from .local_models import _health as _health
from .local_models import _LOADING as _LOADING
from .local_models import _SEEN_LOADED as _SEEN_LOADED
from .routing import _m as _m
from .routing import _read_body as _read_body
