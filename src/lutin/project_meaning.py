"""The files of a project found by their meaning (3.0, F.2): the vectors of the chunks `project_index` cut.

The word index finds « pump » where one writes « pump »; this finds « the part that moves the water ». It only exists when
the person turned the meaning search on (`embeddings`): off, nothing is computed and nothing changes.

- **No new table.** The vectors live in `vectors` (M-5) under the source `project:<id>`, one per different text: a cache,
  computed again from the chunks when it is lost.
- **In the background, after the word index.** `start` follows an indexing run; the texts go by batches and wait while an
  answer is being written: the model of the person comes first on the card. The words answer meanwhile, and what is still
  missing when the time is up is for the next run.
- **The gate decides.** The texts of a project go to the engine through `embeddings.vectors` with their project: what may
  not leave this machine does not.
- **One product.** The vectors of a project are kept as one matrix (numpy): 20,000 chunks are compared in milliseconds.
"""

from __future__ import annotations

import threading
import time

from . import app_context as _context
from . import embeddings, vector_store
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

MATRICES = {}  # project -> (stamp, the ids of the chunks, their matrix); the last few projects only
MATRICES_KEPT = 3
RUNS = {}  # project -> {"thread", "stop"}
RUN_S = 900.0  # one run at most, the waiting for the answers included
PAUSE_S = 1.0
LOCK = threading.Lock()


def source_of(project: str) -> str:
    return "project:" + project


def ready() -> bool:
    """True when the person turned the meaning search on and the vectors have their table."""
    return embeddings.active() and vector_store.ready() and time.time() >= embeddings.FAILURE["jusqua"]


def _chunks(project: str) -> list[tuple[int, str]]:
    from . import store

    with store.LOCK:
        return (
            store.connection()
            .execute("SELECT id, text FROM map_chunks WHERE project = ? ORDER BY id", (project,))
            .fetchall()
        )


def _stamp(project: str, model: str) -> tuple:
    """What tells that the chunks or their vectors changed."""
    from . import store

    with store.LOCK:
        connection = store.connection()
        chunks = connection.execute(
            "SELECT count(*), coalesce(max(id), 0), coalesce(sum(id), 0) FROM map_chunks WHERE project = ?", (project,)
        ).fetchone()
        vectors = connection.execute(
            "SELECT count(*), coalesce(max(rowid), 0) FROM vectors WHERE source = ? AND model = ?",
            (source_of(project), model),
        ).fetchone()
    return (model, *chunks, *vectors)


def start(project: str) -> None:
    """Compute the missing vectors of `project` in a thread, unless one is at it already or the search is off."""
    if not ready():
        return
    with LOCK:
        run = RUNS.get(project)
        if run is not None and run["thread"].is_alive():
            return
        stop = threading.Event()
        thread = threading.Thread(target=_run, args=(project, stop), daemon=True, name="vecteurs-projet")
        RUNS[project] = {"thread": thread, "stop": stop}
        thread.start()


def _run(project: str, stop) -> None:
    try:
        fill(project, stop)
    except Exception as error:  # never let a run end in silence: the next one starts again
        _m.log_event(f"vectors of the project files ({project}): {error}")


def _close():
    with LOCK:
        runs = list(RUNS.values())
    for run in runs:
        run["stop"].set()
    return [run["thread"] for run in runs]


def fill(project: str, stop=None, budget_s: float = RUN_S) -> dict:
    """Compute the vectors the chunks of `project` lack. Returns {"total", "missing"} as it stands at the end."""
    if not ready():
        return {"total": 0, "missing": 0}
    texts = {embeddings._key(text): text for _, text in _chunks(project)}
    left = compute(source_of(project), project, texts, stop or threading.Event(), time.monotonic() + budget_s)
    return {"total": len(texts), "missing": left}


def compute(source: str, project: str | None, texts: dict, stop, deadline: float) -> int:
    """Give each of `texts` ({key: text}, all of `project`) its vector under `source`, forget those of other texts, and
    return how many are still missing when it stops: at `deadline`, on `stop`, or when the engine does not answer."""
    model = embeddings.model_name()
    known = vector_store.keys(source, model)
    if known - set(texts):
        vector_store.drop(source, model, known - set(texts))
    missing = [key for key in texts if key not in known]
    done = 0
    while done < len(missing):
        if stop.is_set() or time.monotonic() >= deadline:
            break
        if _m.ACTIVE_TURNS:
            stop.wait(PAUSE_S)
            continue
        batch = missing[done : done + embeddings.BATCH]
        try:
            found = embeddings.vectors([texts[key] for key in batch], model, project=project)
        except (OSError, ValueError) as error:  # URLError is an OSError
            embeddings.FAILURE["jusqua"] = time.time() + embeddings.PAUSE_AFTER_FAILURE
            _m.log_event(f"vectors of {source}: {error}")
            break
        vector_store.add(source, model, dict(zip(batch, found, strict=False)))
        done += len(batch)
    return len(missing) - done


def asked(query: str, model: str, project: str | None):
    """The vector of a question, or None when the engine does not answer (it is then left alone for a minute)."""
    import numpy

    try:
        return numpy.asarray(embeddings.vectors([query[:900]], model, project=project)[0], dtype=numpy.float32)
    except (OSError, ValueError, IndexError) as error:
        embeddings.FAILURE["jusqua"] = time.time() + embeddings.PAUSE_AFTER_FAILURE
        _m.log_event(f"meaning search ({project}): {error}")
        return None


def _matrix(project: str, model: str):
    """(the ids of the chunks that have a vector, their matrix), read again only when something changed."""
    import numpy  # only when the meaning search is on: it takes a while to load

    stamp = _stamp(project, model)
    with LOCK:
        kept = MATRICES.get(project)
    if kept is not None and kept[0] == stamp:
        return kept[1], kept[2]
    vectors = vector_store.load(source_of(project), model)
    size = len(next(iter(vectors.values()), ()))
    ids, rows = [], []
    for ident, text in _chunks(project):
        vector = vectors.get(embeddings._key(text))
        if vector is not None and len(vector) == size:
            ids.append(ident)
            rows.append(numpy.frombuffer(vector, dtype=numpy.float32))
    matrix = numpy.stack(rows) if rows else numpy.zeros((0, 0), dtype=numpy.float32)
    with LOCK:
        MATRICES.pop(project, None)
        while len(MATRICES) >= MATRICES_KEPT:
            MATRICES.pop(next(iter(MATRICES)))
        MATRICES[project] = (stamp, ids, matrix)
    return ids, matrix


def ranked(project: str, query: str, limit: int) -> list[int]:
    """The ids of the chunks closest in meaning to `query`, the best first; [] when the meaning search is off, has nothing
    yet for this project, or does not answer (the words answer alone)."""
    if not ready():
        return []
    import numpy  # only when the meaning search is on: it takes a while to load

    model = embeddings.model_name()
    ids, matrix = _matrix(project, model)
    if not ids:
        return []
    question = asked(query, model, project)
    if question is None or question.shape[0] != matrix.shape[1]:
        return []  # no answer, or another model answers under the same name
    close = matrix @ question
    best = numpy.argsort(-close, kind="stable")[:limit]
    return [ids[place] for place in best if close[place] >= embeddings.THRESHOLD]


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, MATRICES, RUNS, close=_close)
