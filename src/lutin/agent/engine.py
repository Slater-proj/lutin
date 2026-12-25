"""Which engine answers: the registration of the engines, the engine chosen in the settings (and the one of this
machine), its state, the side, vision and fallback models, the video memory warnings, and the routing of a request to
another model."""

from .. import observatory
from .. import model_router
from .. import llamacpp_engine
from .. import engines
from .. import gate
from .. import locality
from .. import offline
from .. import auxiliary_models
from .. import provider_retry
from .. import providers
from ..i18n import t as _t
import os
import re
import time
import urllib.error
from dataclasses import dataclass, field
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .ollama import OllamaEngine
from .. import app_context as _context


@dataclass
class SideChoice:
    """Who answers one small task: an engine and a model, where the choice came from (function, general or main), and the
    entries that were left aside with the reason."""

    function: str
    engine: object
    engine_id: str
    model: str
    source: str
    skipped: list = field(default_factory=list)


def side_choices(r, function, offline_active=None):
    """The ordered candidates for a small task of this function: the auxiliary model the person set for it (or the general
    one) when it can be used, then always the main model, which is the fallback (V2 PROVIDER-003).

    An entry is left aside, with the reason noted in `skipped` of the main choice, when its engine is not configured, is
    a remote one in strict offline mode (no auxiliary call leaves the machine), or does not have the model installed.
    """
    main_id = r.get("moteur") or engines.OLLAMA
    main = SideChoice(function, agent.current_engine(r), main_id, r["modele"], auxiliary_models.FROM_MAIN, [])
    entry, source = auxiliary_models.entry_for(r, function)
    if not entry:
        return [main]
    engine_id, model = auxiliary_models.split_entry(entry, engines.valid)
    if offline_active is None:
        offline_active = bool(engines.CONTEXT["hors_ligne"]())
    if engine_id and engine_id != main_id:
        engine = provider_retry.configured(engine_id)
        if engine is None:
            main.skipped.append((entry, auxiliary_models.NOT_CONFIGURED))
            return [main]
        if not provider_retry.allowed(engine, offline_active):
            main.skipped.append((entry, auxiliary_models.OFFLINE))
            return [main]
        if gate.refused(engine, r.get("_project")) is not None:
            main.skipped.append((entry, auxiliary_models.POLICY))
            return [main]
        installed = _installed(engine.models)
    else:
        engine_id, engine = main_id, main.engine
        if model == r["modele"]:
            return [main]
        installed = _installed(agent.engine_state)
    if model not in installed:
        main.skipped.append((entry, auxiliary_models.MISSING))
        return [main]
    return [SideChoice(function, engine, engine_id, model, source), main]


def _installed(read):
    """The installed models an engine lists, or nothing when it does not answer (the main model then serves)."""
    try:
        return list(read()["installes"])
    except (KeyError, OSError, ValueError, TypeError, urllib.error.URLError):
        return []


def side_model(r, function=None):
    """The model for small tasks that need no reasoning (sheet update, summaries, titles).

    The one set for this function, else the general one chosen in Settings, if it is installed on the main engine, else the
    conversation's model. A small model is faster there, but two loaded models need memory (and Ollama reloads one at
    every change if OLLAMA_MAX_LOADED_MODELS is 1): it is a choice, never a default.
    """
    first = side_choices(r, function or "")[0]
    same_engine = first.engine_id == (r.get("moteur") or engines.OLLAMA)
    return first.model if same_engine else r["modele"]


def side_chat(r, function, body, timeout):
    """One non-streaming request for a small task, answered by the auxiliary model of its function, and by the main model
    when that one cannot answer (an engine that is down, a model that fails). Raises what the last candidate raised."""
    return _first_answer(side_choices(r, function), r, function, body, timeout)


def near_chat(r, function, body, timeout):
    """`side_chat` for a text the person was told does not leave: an auxiliary model that is on the Internet, or farther than the engine
    in use (which already has the conversation), is not asked. ValueError when no model is near enough."""
    choices = side_choices(r, function)
    here = gate.place_of(choices[-1].engine)
    near = [
        choice
        for choice in choices
        if is_near(choice.engine) and not locality.farther(gate.place_of(choice.engine), here)
    ]
    if not near:
        raise ValueError(_t("Aucun modèle proche ne peut lire ce texte : il ne part pas."))
    return _first_answer(near, r, function, body, timeout)


def is_near(engine):
    """Whether what this engine is given stays with the person: this machine, a paired one, or one of the local network."""
    return gate.place_of(engine) != locality.INTERNET


def _first_answer(choices, r, function, body, timeout):
    origin = gate.of_settings(r, function)
    for choice in choices[:-1]:
        try:
            return gate.chat(choice.engine, dict(body, model=choice.model), timeout, origin)
        except (urllib.error.URLError, OSError, ValueError) as error:
            _m.log_event(
                f"Modèle annexe « {choice.model} » ({choice.engine_id}) hors d'atteinte pour {function} : {error!r}. "
                "Le modèle principal répond."
            )
    last = choices[-1]
    return gate.chat(last.engine, dict(body, model=last.model), timeout, origin)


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


def answers_online(r):
    """Does an online provider answer this request? The person chose that model: the router, the vision model and the
    recoveries, which pick among the models of this machine, leave it alone (its engine would be sent a name it does not
    have)."""
    return getattr(agent.current_engine(r), "online", False) is True


def vision_model(current, settings=None):
    """An already installed model that understands images, or None: the one the person set for the vision function
    first (when it is on the main engine), then the catalogue's "vision" role."""
    if settings is not None and answers_online(settings):
        return None
    if settings is not None:
        chosen = side_choices(settings, auxiliary_models.VISION)[0]
        if chosen.source != auxiliary_models.FROM_MAIN and chosen.engine_id == (
            settings.get("moteur") or engines.OLLAMA
        ):
            return chosen.model if chosen.model != current else None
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
    journal=lambda text: _m.log_event(text),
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
for _online_class in providers.ONLINE:
    engines.save(_online_class())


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

        # a team worker (ADR 0028, G-4) is never answered by this engine in the machine's place
        if r.get("_equipe"):
            from .. import team

            return machines.route(local, r, fallback=False, on_lost=team.machine_lost_hook(r.get("_mission", "")))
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
    """(models installed for chatting, those too big or measured too slow here, models of the paired machines).

    What the router needs. Never waits for the network (the machines are read from the cache).
    """
    from .. import embeddings, machines, measured_speed

    installed = [n for n in agent.engine_state().get("installes", []) if not embeddings.is_search_model(n)]
    try:
        vram, ram = _m.video_memory(), _m.system_memory()
        budget = (vram["total"] / 1024**3) if vram else ((ram["total"] / 1024**3) * 0.6 if ram else 0)
    except Exception:  # noqa: BLE001  (a failing measure must not prevent answering)
        budget = 0
    too_big = {n for n in installed if budget and (model_router.size_gb(n, _m.MODELS) or 0) > budget * 0.95}
    try:
        too_big |= measured_speed.too_slow(_m.current_engine().id) & set(installed)  # measured here: no need to guess
    except Exception:  # noqa: BLE001
        pass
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
    """Automatic model choice (the "routage" setting), once per request, never during a mission, and never in the place of a
    model picked by hand (for the turn, or in the preset of the project).

    Never raises: at worst, the chosen model stays the same.
    """
    try:
        if (
            not r.get("routage")
            or r.get("_modele_choisi")
            or r.get("_mission")
            or r.get("essai_a_blanc")
            or answers_online(r)
        ):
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
        if not r.get("routage") or r.get("_mission") or r.get("_monte") or answers_online(r):
            return False
        installed, too_big, remote = agent.routing_context()
        choice = model_router.biggest(r["modele"], installed, _m.MODELS, too_big, remote, exiger_reflexion=False)
        if not choice:
            return False
        r["_monte"] = True
        apply_choice(r, dict(choice, profil="reprise"), emit, conv_id, reason)
        body["model"] = r["modele"]
        # The bigger model has its own length (a trained length, an engine's limit): the request carries it.
        agent.fit_window(r, emit, conv_id)
        if isinstance(body.get("options"), dict):
            body["options"]["num_ctx"] = r["num_ctx"]
        return True
    except Exception as error:  # noqa: BLE001
        _m.log_event(f"Routeur de modèles (reprise) : {error!r}")
        return False


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CARD_WARNED)
