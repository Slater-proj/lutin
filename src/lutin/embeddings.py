"""Semantic search (optional): find a passage of the conversation even when it does not use the same words as the question.

The word search (recall.py) finds "prison" when one writes "prison", not "détention". A small embedding model of Ollama
(nomic-embed-text, about 270 MB) turns each passage into a vector of numbers: two passages with the same meaning have close
vectors. Lutin combines both searches (rank merging): the words AND the meaning.

Safety rules:
- switched off by default; without the installed model, or when Ollama does not answer, Lutin falls back to the word search,
  without an error (and does not insist for a minute);
- the vectors are kept on disk (donnees/embeddings/<conversation>.json), one per passage: a passage is vectorised only once;
- the vectorising of the missing passages is time-limited at each answer (a long conversation is vectorised over a few
  answers, without ever making the user wait long);
- the minimal similarity avoids giving the model passages that are only "vaguely close";
- installing the model is a download started by the button of the page, in the background, with its progress."""

import array
import base64
import hashlib
import json
import math
import operator
import re
import threading
import time
import urllib.error
import urllib.request

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from . import gate, outbound_policy, projects
from . import vector_store
from . import app_context as _context

DEFAULT_MODEL = "nomic-embed-text"
RE_MODEL = re.compile(r"^[A-Za-z0-9_./:-]{1,100}$")
# passages turned into vectors, per call
BATCH = 16
# minimal similarity (cosine) to count as "the same meaning"
THRESHOLD = 0.55
# seconds without retrying after a failure (model missing, Ollama switched off)
PAUSE_AFTER_FAILURE = 60
FAILURE = {"jusqua": 0.0, "vu": False}
INSTALLED_CACHE = {"t": 0.0, "v": False, "modele": ""}
LOCK = threading.Lock()


def active():
    """Is the search by meaning switched on in the settings?"""
    return bool(_m.settings().get("recherche_sens"))


def model_name():
    """The embedding model: the setting when it is a valid name, otherwise DEFAULT_MODEL."""
    m = str(_m.settings().get("modele_embeddings") or DEFAULT_MODEL).strip()
    return m if RE_MODEL.match(m) else DEFAULT_MODEL


def installed(force=False):
    """Is the model installed on the chosen engine? (answer kept for 20 seconds: the page asks often)"""
    model = model_name()
    if not force and INSTALLED_CACHE["modele"] == model and time.time() - INSTALLED_CACHE["t"] < 20:
        return INSTALLED_CACHE["v"]
    base = model.split(":")[0]
    v = any(
        n.split(":")[0] == base
        for n in (_m.engine_state() if _m.current_engine().id != "ollama" else _m.ollama_state()).get("installes", [])
    )
    INSTALLED_CACHE.update({"t": time.time(), "v": v, "modele": model})
    return v


def is_search_model(name):
    """True for the search-by-meaning model (it does not chat: it is never offered as a conversation model)."""
    from . import model_info

    base = str(name).split(":")[0]
    if base == model_name().split(":")[0]:
        return True
    return bool((model_info.already_known(str(name), _m.DATA) or {}).get("embedding"))


def state():
    """What the settings page shows about the search by meaning: on or off, model, installed or not, download."""
    return {"actif": active(), "modele": model_name(), "installe": installed(), "installation": installation_state()}


# --------------------------------------------------------------------------- vectors
def _normalize(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return array.array("f", (x / n for x in v))


def vectors(texts, model=None, timeout=60, project=outbound_policy.NO_PROJECT):
    """The (normalised) vectors of a list of texts, computed by Ollama. Raises ValueError/URLError when Ollama does not
    answer or when the model is missing. `project`: the one these texts come from (the outbound gate asks what it lets leave)."""
    # Ollama, or the chosen engine (llama.cpp in router mode, external server)
    origin = gate.Origin(project, gate.MEANING)
    items = gate.embeddings(
        _m.current_engine(), model or model_name(), [str(t)[:1500] or " " for t in texts], timeout, origin
    )
    return [_normalize(v) for v in items]


def _key(text):
    return hashlib.sha1(str(text)[:1500].encode("utf-8")).hexdigest()[:16]


def _path(ident):
    return _m.DATA / "embeddings" / (str(ident) + ".json")


def _load(ident, model):
    if vector_store.ready():  # after M-5: the store (V2 P-7)
        return vector_store.load("conversation:" + str(ident), model)
    raw = _m.read_json(_path(ident), {})
    if raw.get("modele") != model:
        # another embedding model: its vectors cannot be compared with these
        return {}
    cache = {}
    for h, b64 in (raw.get("v") or {}).items():
        try:
            v = array.array("f")
            v.frombytes(base64.b64decode(b64))
            cache[h] = v
        except (ValueError, TypeError):
            continue
    return cache


def _save(ident, model, cache, kept):
    """Writes the vectors of these passages only (those that no longer exist in the conversation are forgotten)."""
    from . import storage

    if storage.is_temporary(ident):  # a temporary chat keeps nothing on disk
        return
    if vector_store.ready():
        vector_store.save("conversation:" + str(ident), model, cache, kept)
        return
    v = {h: base64.b64encode(cache[h].tobytes()).decode("ascii") for h in kept if h in cache}
    _m.write_atomic(_path(ident), json.dumps({"modele": model, "v": v}))


def remove(ident):
    """Deletes the vector file of a conversation, without an error when it is already gone."""
    from . import storage

    if vector_store.ready():
        vector_store.remove("conversation:" + str(ident))
    try:
        storage.delete_file(_path(ident))
    except OSError:
        pass


def clean_orphans(existing_ids):
    """Deletes the vector files of the conversations that no longer exist; returns how many were deleted."""
    n = 0
    if vector_store.ready():
        for ident in vector_store.conversation_sources() - set(existing_ids):
            vector_store.remove("conversation:" + ident)
            n += 1
    try:
        for f in (_m.DATA / "embeddings").glob("*.json"):
            if f.stem not in existing_ids:
                f.unlink(missing_ok=True)
                n += 1
    except OSError:
        pass
    return n


def similarities(ident, pieces, question, budget=8.0, source=None, project=None):
    """{index of the piece: similarity with the question} for the pieces already turned into vectors. The missing pieces are
    turned into vectors while `budget` seconds have not passed (the rest at the following answers).
    {} when the search by meaning is off, when the model is missing or when Ollama does not answer.
    `source`: another owner than a conversation (`memory`), kept in the store only (after M-5). `project`: the one the pieces come from,
    by default the one of the conversation."""
    if not active() or time.time() < FAILURE["jusqua"] or not pieces:
        return {}
    if source is not None and not vector_store.ready():
        return {}
    model = model_name()
    start = time.time()
    try:
        if project is None and ident:
            project = projects.of_conversation_id(ident)
        q = vectors([question], model, project=project)[0]
        cache = _load(ident, model) if source is None else vector_store.load(source, model)
        missing = [(i, _key(m["texte"])) for i, m in enumerate(pieces) if _key(m["texte"]) not in cache]
        new = False
        for a in range(0, len(missing), BATCH):
            if time.time() - start > budget:
                break
            batch = missing[a : a + BATCH]
            for (_, h), v in zip(
                batch, vectors([pieces[i]["texte"] for i, _ in batch], model, project=project), strict=False
            ):
                cache[h] = v
            new = True
        if new:
            kept = {_key(m["texte"]) for m in pieces}
            if source is None:
                _save(ident, model, cache, kept)
            else:
                vector_store.save(source, model, cache, kept)
        FAILURE["vu"] = False
    except (urllib.error.URLError, OSError, ValueError) as error:
        FAILURE["jusqua"] = time.time() + PAUSE_AFTER_FAILURE
        if not FAILURE["vu"]:
            FAILURE["vu"] = True
            _m.log_event(f"Recherche par le sens indisponible ({error!r}) : recherche par mots seulement.")
        return {}
    sims = {}
    for i, m in enumerate(pieces):
        v = cache.get(_key(m["texte"]))
        if v is not None and len(v) == len(q):
            sims[i] = sum(
                map(operator.mul, q, v)
            )  # the cosine (both are normalised); map is twice as fast as a generator
    return sims


# --------------------------------------------------------------------------- installing the model
def installation_state():
    """Where the download of the search model stands: {etat: '' | 'en cours' | 'fini' | 'erreur', fait, total, erreur}. It is
    the same tracking as for every model (Models tab)."""
    p = _m.PULLS.get(model_name()) or {}
    status = {"en cours": "en cours", "termine": "fini", "erreur": "erreur"}.get(p.get("statut"), "")
    return {
        "etat": status,
        "fait": int(p.get("fait") or 0),
        "total": int(p.get("total") or 0),
        "erreur": str(p.get("texte") or "") if status == "erreur" else "",
        "texte": str(p.get("texte") or ""),
    }


def start_installation():
    """Downloads the search model into Ollama, in the background: it appears in the Models tab like the others (progress,
    removal)."""
    _m.install_model(model_name())
    INSTALLED_CACHE["t"] = 0.0
    FAILURE["jusqua"] = 0.0
    return installation_state()


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, FAILURE, INSTALLED_CACHE, initial=True)
