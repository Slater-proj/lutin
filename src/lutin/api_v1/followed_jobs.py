"""/api/v1/jobs: the followed jobs of the model (a long command it started with `suivre`, V2 X-3, ADR 0026).

List them, read one (its state and the end of its output), cancel one. Reading is `session`; cancelling is
`configurator`: it kills a process tree. Cancelling here goes through `followed_jobs.cancel`, which kills the job's own
recorded process tree and nothing else. An id that is unknown or not shaped like one (`followed_jobs` validates it) is a
404 with the code `job_not_found`.
"""

from __future__ import annotations

from .. import followed_jobs as _jobs
from .routing import CONFIGURATOR, SESSION, ApiError, route


def _unknown(error):
    return ApiError(404, "job_not_found", str(error))


@route("GET", "/jobs", SESSION)
def jobs_list(request):
    """{"jobs": [state]}: every followed job, oldest first; a state has id, command, folder, conversation, pid, started,
    ended, exit, reason, timeout, running, seconds."""
    return {"jobs": _jobs.listing()}


@route("GET", "/jobs/{id}", SESSION)
def jobs_read(request):
    """The state of the job and `output`, the end of what it printed."""
    try:
        state = _jobs.status(request.params["id"])
        return dict(state, output=_jobs.tail(state["id"]))
    except _jobs.JobError as error:
        raise _unknown(error) from None


@route("POST", "/jobs/{id}/cancel", CONFIGURATOR)
def jobs_cancel(request):
    """Stops the job (and its sub-processes); the state after it. A job already over is returned as it is."""
    try:
        return _jobs.cancel(request.params["id"])
    except _jobs.JobError as error:
        raise _unknown(error) from None
