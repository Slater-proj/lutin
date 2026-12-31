"""How much of a model works for each word, read in the first kilobytes of its remote file (3.0, E.3).

A model with experts (Mistral Small 4: 119 billion parameters, 6 at work) answers ten times faster than its size says,
and keeps most of itself in the memory without harm. Judged on its size alone it looks « too big » or « too slow », and
the lists would hide the very models a good machine is bought for. The name says it sometimes (« 35B-A3B »), the
catalogue of Lutin when it knows the model; for every other one, the start of the file does: the shape of the model is
written before the words of its tokenizer, so a few kilobytes are enough.

What cannot be read leaves the careful verdict as it was: nothing here fails.
"""

import concurrent.futures
import io
import threading
import time

from . import (
    app_context as _context,
    fit_assistant,
    gguf_model,
    model_info,
    offline,
    ollama_registry,
    placement,
    updates,
)

HEAD = 64 << 10  # bytes read of each file
WAIT_S = 10  # for one answer
PATIENCE_S = 4.0  # for a whole page of results; what comes later serves the next search
AGAIN_S = 600  # a model that could not be read is asked again after this long
KEPT = 2000  # models remembered
# The share of a model at work in the best case known: a model still too big with it is not worth a request.
BEST_CASE = {"params_b": 100, "actifs_b": 4}
UNSURE = ("limite", "trop_gros")

_known = {}  # address of the model -> (when, entry)
_lock = threading.Lock()


def _entry(head):
    """What the first bytes of a GGUF file say of the model, in the shape of an entry of the catalogue; {} when nothing."""
    facts = gguf_model.beginning(io.BytesIO(head))
    if not facts:
        return {}
    entry = {"params_b": 100, "actifs_b": 100, "couches": facts["layers"]}  # only the share matters: out of a hundred
    count, used = facts["experts"], facts["experts_used"]
    if 0 < used < count:
        fixed = model_info.FIXED_EXPERT_SHARE
        entry.update(actifs_b=100 * (fixed + (1 - fixed) * used / count), experts=(count, used))
    if facts["context"]:
        entry["ctx_max"] = facts["context"]
    cache = gguf_model.cache_bytes(facts, placement.WANTED_CONTEXT)
    if cache:
        entry["kv_mo_1k"] = cache / placement.WANTED_CONTEXT * 1000 / (1 << 20)
    return entry


def of(engine, ref, revision="", http=None):
    """The entry of a remote model (`revision`: one of its GGUF files), {} when it cannot be read."""
    if offline.is_active():
        return {}
    key = f"{ref} {revision}"
    with _lock:
        when, entry = _known.get(key, (0.0, None))
    if entry or (entry is not None and time.time() - when < AGAIN_S):
        return entry
    entry, http = {}, http or updates.http_get
    try:
        addresses = fit_assistant.addresses(engine, ref, revision, http)
        if addresses:
            status, _headers, body = http(addresses[0], {"Range": f"bytes=0-{HEAD - 1}"}, WAIT_S, taille_max=HEAD)
            entry = _entry(body[:HEAD]) if status == 206 else {}
    except (OSError, ValueError, ollama_registry.RegistryError):
        pass  # no answer, or another format: the careful verdict stays
    with _lock:
        if len(_known) >= KEPT:
            _known.clear()
        _known[key] = (time.time(), entry)
    return entry


def lightest(engine, ref, files):
    """The entry of the model `ref` of a repository, read in the first of its `files`: every precision has its shape.
    None is asked when the name or the catalogue already says it."""
    known = fit_assistant.catalogue_entry(ref)
    if known or fit_assistant.share_in_name(ref):
        return known
    return of(engine, ref, files[0]) if files else None


def judged(engine, models, judge):
    """The models of the library of Ollama with the verdict of each size (`model_discovery.evaluate_sizes`), those with
    experts judged as such. `judge(gb, entry=…, name=…)` is the verdict of this machine."""
    from . import model_discovery

    evaluated = model_discovery.evaluate_sizes(models, judge)
    doubtful = []
    for model in evaluated:
        for size, found in model["evaluations"].items():
            tag = f"{model['nom']}:{size}"
            if found.get("niveau") not in UNSURE:
                continue
            entry = fit_assistant.catalogue_entry(tag)
            if entry:
                found.update(judge(found["go"], entry=entry, name=tag))
            elif judge(found["go"], entry=BEST_CASE, name=tag)["niveau"] != "trop_gros":
                doubtful.append((found, tag))
    if doubtful:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="expert-share")
        jobs = {pool.submit(of, engine, tag): (found, tag) for found, tag in doubtful}
        done, _late = concurrent.futures.wait(jobs, timeout=PATIENCE_S)
        pool.shutdown(wait=False)
        for job in done:
            found, tag = jobs[job]
            if not job.exception() and job.result():
                found.update(judge(found["go"], entry=job.result(), name=tag))
    return evaluated


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _known)
