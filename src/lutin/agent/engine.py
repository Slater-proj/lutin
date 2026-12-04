"""Which engine answers: the registration of the engines, the engine chosen in the settings (and the one of this
machine), its state, the side, vision and fallback models, the video memory warnings, and the routing of a request to
another model."""

from .. import observatory
from .. import model_router
from .. import llamacpp_engine
from .. import engines
from .. import offline
from ..i18n import t as _t
import os
import re
import time
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .ollama import OllamaEngine
from .. import app_context as _context


def side_model(r):
    """The model for small tasks that need no reasoning (sheet update, summaries, titles).

    The one chosen in Settings if it is installed, else the conversation's model. A small model is faster there, but
    two loaded models need memory (and Ollama reloads one at every change if OLLAMA_MAX_LOADED_MODELS is 1): it is a
    choice, never a default.
    """
    chosen = str(r.get("modele_annexe") or "").strip()
    if chosen and chosen != r["modele"]:
        try:
            if chosen in agent.engine_state()["installes"]:
                return chosen
        except (KeyError, OSError, ValueError):
            pass
    return r["modele"]


# Model -> time of the last "it does not fit on the graphics card" warning.
CARD_WARNED = {}
# Seconds: once per model and per half hour, not with every answer.
CARD_WARNING_DELAY = 1800


def has_graphics_card():
    """False on a machine without a usable graphics card: everything runs on the processor, which is known, no need
    to repeat it with every answer. True if we do not know yet."""
    from .. import model_fit

    profile = model_fit.ready_profile()
    return profile is None or not profile.sans_gpu()


def _estimate_before_load(r, emit):
    """Before loading the model: if it does not fit (or barely), say so and suggest what to do.

    Once per model and per half hour. It blocks nothing (the resource guard does that).
    """
    try:
        from .. import model_fit, memory_estimate

        m = next((x for x in _m._CATALOGUE["modeles"] if x["id"] == r["modele"]), None)
        profile = model_fit.ready_profile()
        if m is None or profile is None or agent.current_engine(r).in_memory(r["modele"]):
            return
        verdict = memory_estimate.estimate(m, int(r["num_ctx"]), profile)
        if verdict["niveau"] in ("trop_gros", "sature") and _warn_once("estimation:" + r["modele"]):
            emit(
                {
                    "type": "info",
                    "texte": "⚠ "
                    + verdict["texte"]
                    + (" " + " ".join(verdict["conseils"]) if verdict["conseils"] else ""),
                }
            )
    except Exception:  # noqa: BLE001  (a failed estimate must never prevent answering)
        pass


def short_of_video_memory(detail):
    """Does the engine say the model does not fit in the graphics card?

    Not when the rest of the message gives another cause (a truncated file, a badly encoded log): we would wrongly
    advise taking a lighter model.
    """
    return bool(RE_VIDEO_MEMORY.search(detail)) and not RE_OTHER_LOAD_CAUSE.search(detail)


def _warn_once(model, now=time.time):
    instant = now()
    if instant - CARD_WARNED.get(model, 0) < CARD_WARNING_DELAY:
        return False
    CARD_WARNED[model] = instant
    return True


def vision_model(current):
    """An already installed model that understands images (the catalogue's "vision" role first), or None."""
    installed = agent.engine_state()["installes"]
    candidates = [m["id"] for m in _m.MODELS if m["id"] in installed and "vision" in (m.get("capacites") or [])]
    candidates.sort(key=lambda i: next((0 for m in _m.MODELS if m["id"] == i and m["role"] == "vision"), 1))
    return next((i for i in candidates if i != current), None)


def fallback_model(current, kind):
    """Another already installed model, to help out when the current model fails.

    A fast model for failed tool calls, a lighter one for crashes.
    """
    installed = agent.engine_state()["installes"]
    order = ("rapide", "leger") if kind == "outil" else ("leger", "rapide")
    for role in order:
        for m in _m.MODELS:
            if m["role"] == role and m["id"] != current and m["id"] in installed:
                return m["id"]
    return None


engines.save(OllamaEngine())
engines.CONTEXT.update(
    donnees=lambda: _m.DATA,
    en_docker=lambda: bool(os.environ.get("LUTIN_DOCKER")),
    hors_ligne=lambda: offline.is_active(),
    profil=lambda: __import__("lutin.model_fit", fromlist=["x"]).ready_profile(),
    profil_attendu=lambda: __import__("lutin.model_fit", fromlist=["x"]).awaited_profile(),
    dossier_ollama=lambda: (
        None if os.environ.get("LUTIN_DOCKER") else __import__("lutin.locations", fromlist=["x"]).models_folder()
    ),
)
engines.save(llamacpp_engine.LlamaCppEngine())
# One engine per program (ADR 0020), in the order of the cards.
for _engine_class in (
    llamacpp_engine.ExLlamaV3Engine,
    llamacpp_engine.LMStudioEngine,
    llamacpp_engine.ColibriEngine,
):
    engines.save(_engine_class())
engines.save(llamacpp_engine.ExternalEngine())


def capabilities(model):
    """What the model can do, according to the chosen engine."""
    return agent.current_engine().model_capabilities(model)


def model_ps(name):
    """Is the model loaded (and its size), according to the chosen engine?"""
    return agent.current_engine().in_memory(name)


def engine_state():
    """{actif, installes, tailles} of the chosen engine: its models, and whether it is ready."""
    return agent.current_engine().models()


def local_engine(r=None):
    """The engine of THIS machine (the one in the settings), never a lent machine.

    It is the one we measure, unload, and whose memory we read.
    """
    r = r if r is not None else _m.settings()
    return engines.by_id(r.get("moteur") or engines.OLLAMA)


def bench_client(r=None):
    """What the benchmark queries: Ollama directly, or the chosen engine (llama.cpp, OpenAI-compatible server) behind
    the benchmark adapter."""
    from .. import bench

    local = agent.local_engine(r)
    return _m._Ollama(_m.OLLAMA) if local.id == engines.OLLAMA else bench.EngineAdapter(local)


def current_engine(r=None):
    """The engine chosen in the settings (Ollama by default, and when the setting is unknown)."""
    r = r if r is not None else _m.settings()
    local = engines.by_id(r.get("moteur") or engines.OLLAMA)
    # A machine is chosen: its conversation requests go to it when it is operational, otherwise this engine answers
    # (silently).
    if r.get("machine"):
        from .. import machines

        return machines.route(local, r)
    return local


# A model that could not load for a reason that is NOT memory: "failed to load" is common to both, the rest says which.
RE_OTHER_LOAD_CAUSE = re.compile(
    r"codec\s+can't\s+(?:en|de)code|unicode(?:en|de)codeerror|extends\s+past\s+end\s+of\s+file|no\s+such\s+file|headertoolarge|incomplete\s+metadata",
    re.I,
)
RE_VIDEO_MEMORY = re.compile(
    r"insufficient\s+vram|out\s+of\s+memory|cuda\s+out\s+of\s+memory|failed\s+to\s+load|not\s+enough\s+(?:gpu\s+)?memory|oom\b",
    re.I,
)


def engine_name(r):
    """The name the user recognises for this answer's engine (Ollama, llama.cpp, ExLlamaV3, Colibri, LM Studio...).

    An ExLlamaV3 error must not begin with "Ollama".
    """
    try:
        from .. import engine_metrics

        return engine_metrics.display_name(agent.current_engine(r))
    except Exception:  # noqa: BLE001  (one more name: never a lost answer)
        return "Ollama"


def routing_context():
    """(models installed for chatting, those too big for the machine, models of the paired machines).

    What the router needs. Never waits for the network (the machines are read from the cache).
    """
    from .. import embeddings, machines

    installed = [n for n in agent.engine_state().get("installes", []) if not embeddings.is_search_model(n)]
    try:
        vram, ram = _m.video_memory(), _m.system_memory()
        budget = (vram["total"] / 1024**3) if vram else ((ram["total"] / 1024**3) * 0.6 if ram else 0)
    except Exception:  # noqa: BLE001  (a failing measure must not prevent answering)
        budget = 0
    too_big = {n for n in installed if budget and (model_router.size_gb(n, _m.MODELS) or 0) > budget * 0.95}
    try:
        remote = machines.remote_models()
    except Exception:  # noqa: BLE001
        remote = []
    return installed, too_big, remote


def apply_choice(r, choice, emit, conv_id, short_reason):
    """Take the chosen model for THIS request (never the setting), say so and record it in the observatory."""
    r["modele"], r["machine"] = choice["modele"], choice.get("machine", "")
    on_machine = _t(" (sur la machine « {} »)").format(choice["machine_nom"]) if choice.get("machine") else ""
    emit(
        {
            "type": "info",
            "texte": "🧭 "
            + _t("Modèle choisi pour cette demande : {}{} — {}.").format(choice["modele"], on_machine, short_reason),
        }
    )
    observatory.record(
        "routage",
        conv_id,
        profil=choice.get("profil", "reprise"),
        modele=choice["modele"],
        machine=choice.get("machine", ""),
        raison=short_reason,
    )


def route_request(r, request, images, emit, conv_id):
    """Automatic model choice (the "routage" setting), once per request, never during a mission.

    Never raises: at worst, the chosen model stays the same.
    """
    try:
        if not r.get("routage") or r.get("_mission") or r.get("essai_a_blanc"):
            return False
        installed, too_big, remote = agent.routing_context()
        choice = model_router.choose(request, installed, r["modele"], _m.MODELS, images, too_big, remote)
        if choice:
            apply_choice(r, choice, emit, conv_id, choice["raison"])
            return True
    except Exception as error:  # noqa: BLE001
        _m.log_event(f"Routeur de modèles : {error!r}")
    return False


def step_up(r, body, emit, conv_id, reason):
    """Recovery: the model just failed (empty answer, text going in circles).

    With the router active, ONE try with a bigger model. True if the model was changed.
    """
    try:
        if not r.get("routage") or r.get("_mission") or r.get("_monte"):
            return False
        installed, too_big, remote = agent.routing_context()
        choice = model_router.biggest(r["modele"], installed, _m.MODELS, too_big, remote, exiger_reflexion=False)
        if not choice:
            return False
        r["_monte"] = True
        apply_choice(r, dict(choice, profil="reprise"), emit, conv_id, reason)
        body["model"] = r["modele"]
        return True
    except Exception as error:  # noqa: BLE001
        _m.log_event(f"Routeur de modèles (reprise) : {error!r}")
        return False


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CARD_WARNED)
