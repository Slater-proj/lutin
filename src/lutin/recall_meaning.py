"""The documents and the past conversations found by their meaning (3.0, F.2): the vectors of the pieces `recall` cut.

`project_meaning` does it for the files of a project; this does it for what `recall` reads: docs/, the skills, the
memories, and every saved conversation. The same rules hold: off unless the person turned the meaning search on, computed
in the background while no answer is being written, each text sent through the outbound gate with its own project.

- **The rows of the current conversation serve again.** A conversation has the source `conversation:<id>` that
  `embeddings.similarities` already fills; the documents of a folder have `documents:<project>`.
- **The words answer first.** The first recall starts the computing and is answered by the words; the next ones have
  both."""

from __future__ import annotations

import threading
import time

from . import app_context as _context
from . import embeddings, outbound_policy, project_meaning, vector_store
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

FAMILIES = ("conversation:", "documents:")
MATRICES = {}  # work folder -> (the pieces, stamp, their places, their matrix); the last few folders only
MATRICES_KEPT = 2
RUNS = {}  # one run at a time, whatever the folder: {"thread", "stop"}
LOCK = threading.Lock()


def source_of(project: str) -> str:
    """The documents of the main folder of `project` ("" for a folder of no project)."""
    return "documents:" + project


def project_of_folder(root) -> str | None:
    """The project whose folder holds `root`, None when it cannot be said (nothing then leaves this machine)."""
    from . import workspaces

    return workspaces.holding(_m.read_config(), root)


def _groups(pieces: list, owner: str | None) -> list[tuple[str, str | None, dict]]:
    """[(source, project the gate is asked for, {key: text})]: the documents, then each conversation."""
    from . import projects, storage

    texts = {}
    for piece in pieces:
        texts.setdefault(piece.get("conv") or "", {})[embeddings._key(piece["texte"])] = piece["texte"]
    groups = []
    if "" in texts:
        # the memories of the person are read with the documents of the folder: the one that lets the least leave decides
        project = None if owner is None else outbound_policy.strictest({outbound_policy.NO_PROJECT, owner})
        groups.append((source_of(owner or ""), project, texts.pop("")))
    for ident, found in texts.items():
        if not storage.is_temporary(ident):  # a temporary chat keeps nothing on disk
            groups.append(("conversation:" + ident, projects.of_conversation_id(ident), found))
    return groups


def start(pieces: list) -> None:
    """Compute the missing vectors of `pieces` in a thread, unless a run is at it already or the search is off."""
    if not pieces or not project_meaning.ready():
        return
    root = _context.root()
    with LOCK:
        run = RUNS.get("run")
        if run is not None and (run["thread"].is_alive() or _complete(run["done"], pieces)):
            return
        stop = threading.Event()
        thread = threading.Thread(target=_run, args=(pieces, root, stop), daemon=True, name="vecteurs-rappel")
        RUNS["run"] = {"thread": thread, "stop": stop, "done": None}
        thread.start()


def _complete(done, pieces: list) -> bool:
    """Were these very pieces all computed, with the model in use now?"""
    return done is not None and done[0] is pieces and done[1] == embeddings.model_name()


def _run(pieces: list, root, stop) -> None:
    try:
        model = embeddings.model_name()
        if not fill(pieces, project_of_folder(root), stop)["missing"]:
            with LOCK:
                RUNS["run"]["done"] = (pieces, model)
    except Exception as error:  # never let a run end in silence: the next recall starts again
        _m.log_event(f"vectors of the documents and conversations: {error}")


def _close():
    with LOCK:
        runs = list(RUNS.values())
    for run in runs:
        run["stop"].set()
    return [run["thread"] for run in runs]


def fill(pieces: list, owner: str | None = "", stop=None, budget_s: float = project_meaning.RUN_S) -> dict:
    """Compute the vectors these pieces lack. Returns {"total", "missing"} as it stands at the end."""
    if not project_meaning.ready():
        return {"total": 0, "missing": 0}
    stop, deadline = stop or threading.Event(), time.monotonic() + budget_s
    total = missing = 0
    for source, project, texts in _groups(pieces, owner):
        left = project_meaning.compute(source, project, texts, stop, deadline)
        total, missing = total + len(texts), missing + left
    return {"total": total, "missing": missing}


def _matrix(pieces: list, model: str):
    """(the places in `pieces` that have a vector, their matrix), read again only when something changed."""
    import numpy  # only when the meaning search is on: it takes a while to load

    root, stamp = str(_context.root()), (model, *vector_store.stamp(FAMILIES, model))
    with LOCK:
        kept = MATRICES.get(root)
    if kept is not None and kept[0] is pieces and kept[1] == stamp:
        return kept[2], kept[3]
    vectors = vector_store.load_families(FAMILIES, model)
    size = max((len(vector) for vector in vectors.values()), default=0)
    places, rows = [], []
    for place, piece in enumerate(pieces):
        vector = vectors.get(embeddings._key(piece["texte"]))
        if vector is not None and len(vector) == size:
            places.append(place)
            rows.append(numpy.frombuffer(vector, dtype=numpy.float32))
    matrix = numpy.stack(rows) if rows else numpy.zeros((0, 0), dtype=numpy.float32)
    with LOCK:
        MATRICES.pop(root, None)
        while len(MATRICES) >= MATRICES_KEPT:
            MATRICES.pop(next(iter(MATRICES)))
        MATRICES[root] = (pieces, stamp, places, matrix)
    return places, matrix


def ranked(pieces: list, query: str, limit: int, wanted, project: str | None = "") -> list[tuple[int, float]]:
    """[(place in `pieces`, similarity)] of those closest in meaning to `query` among those `wanted(piece)` keeps, the
    best first; [] when the search is off, has nothing yet or does not answer. `project`: the one that asks."""
    if not project_meaning.ready():
        return []
    model = embeddings.model_name()
    places, matrix = _matrix(pieces, model)
    asked = project_meaning.asked(query, model, project) if places else None
    if asked is None or asked.shape[0] != matrix.shape[1]:
        return []  # nothing to compare with, or another model answers under the same name
    import numpy

    close, best = matrix @ asked, []
    for row in numpy.argsort(-close, kind="stable"):
        if close[row] < embeddings.THRESHOLD or len(best) >= limit:
            break
        if wanted(pieces[places[row]]):
            best.append((places[row], float(close[row])))
    return best


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, MATRICES, RUNS, close=_close)
