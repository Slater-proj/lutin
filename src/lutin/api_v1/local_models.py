"""The models of this machine: the installed and loaded ones, a download or a removal, the guided choice (the machine,
the catalogue, the
recommendation) and the upkeep (the proposals of the check, the precision variants, the Ollama library)."""

from __future__ import annotations

import os
import time
from pathlib import Path

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import fit_assistant as _fit_assistant
from .. import hardware as _hardware
from .. import machine_probe as _machine_probe
from .. import health as _health
from .. import model_compat as _model_compat
from .. import model_fit as _model_fit
from .. import model_sources as _model_sources
from .. import model_trust
from .. import offline as _offline
from .. import operations as _operations
from ..i18n import t as _t
from .routing import CONFIGURATOR, SESSION, ApiError, route
from .machines import _remote_models
from .. import app_context as _context


# --------------------------------------------------------------------------------------------------------------- models
DOWNLOAD_STATES = {"en cours": "downloading", "termine": "done", "erreur": "failed", "arrete": "stopped"}


def _download(name, stored):
    return {
        "name": name,
        "state": DOWNLOAD_STATES.get(stored.get("statut"), "failed"),
        "done_bytes": int(stored.get("fait") or 0),
        "total_bytes": int(stored.get("total") or 0),
        "text": str(stored.get("texte") or ""),
        "restart_engine_advised": stored.get("aide") == "redemarrer",
        "update_engine_advised": stored.get("aide") == "mettre_a_jour",
    }


@route("GET", "/models", SESSION)
def models(request):
    """What the model selector needs: the models of the chosen engine, the one in use, whether Lutin picks one for each
    request (`automatic`, the setting `routing`), and the downloads started since Lutin was launched. A model that only
    serves the search by meaning is not one of them: it cannot answer."""
    from .. import embeddings

    state = _m.engine_state()
    sizes = state.get("tailles") or {}
    answering = [name for name in state["installes"] if not embeddings.is_search_model(name)]
    return {
        "engine": _m.current_engine().id,
        "running": bool(state["actif"]),
        "current": str(_m.settings().get("modele") or ""),
        "automatic": bool(_m.settings().get("routage")),
        "models": [{"name": name, "size_bytes": sizes.get(name)} for name in answering],
        "downloads": [_download(name, stored) for name, stored in sorted(_m.PULLS.items())],
        "remote": _remote_models(),
    }


@route("GET", "/models/loaded", SESSION)
def models_loaded(request):
    """Is the model in use in the memory of this machine right now? `{"engine", "model", "known", "loaded", "state",
    "loading_bytes", "size_bytes", "vram_bytes"}`. `known` is false when the engine cannot
    say (a server Lutin only connects to, a model of another machine): the page then shows nothing rather than a « not
    loaded » that may be wrong. A model that is not loaded is loaded by the first
    message (the engines load on demand), which waits for it. `state`: loaded, loading (a turn waits for it;
    `loading_bytes` is what the graphics card took since), not_loaded, unknown."""
    engine = _m.current_engine()
    settings = _m.settings()
    model = str(settings.get("modele") or "")
    answer = {
        "engine": engine.id,
        "model": model,
        "known": False,
        "loaded": False,
        "state": "unknown",
        "loading_bytes": 0,
        "size_bytes": 0,
        "vram_bytes": 0,
    }
    if not model or settings.get("machine") or not engine.load_is_known():
        return answer
    key = (engine.id, model)
    held = engine.in_memory(model)
    answer.update(known=True, state="not_loaded")
    if held:
        _SEEN_LOADED.add(key)
        _LOADING.pop(key, None)
        answer.update(
            loaded=True, state="loaded", size_bytes=int(held.get("taille") or 0), vram_bytes=int(held.get("vram") or 0)
        )
    elif _m.ACTIVE_TURNS and key in _SEEN_LOADED:
        answer.update(
            loaded=True, state="loaded"
        )  # a server busy generating (TabbyAPI) is late to say it holds the model it was seen holding
    elif _m.ACTIVE_TURNS:
        answer.update(
            state="loading", loading_bytes=_loading_bytes(key)
        )  # a turn waits for it: the engines load on the first request
    else:
        _SEEN_LOADED.discard(key)
        _LOADING.pop(key, None)
    return answer


_SEEN_LOADED = set()  # (engine, model) the engine said it held, forgotten when it says otherwise with no turn running
_LOADING = {}  # (engine, model) -> memory used on the graphics card when the load was first seen


def _loading_bytes(key):
    """How much the memory of the graphics card has grown since the load began: what the pill shows climbing. 0 without
    a card that says it (nvidia-smi).
    The start is the last measure taken before (the resource guard measures just before a turn), when it is recent;
    otherwise the first one seen loading."""
    before = _health.MEMO.get("vram")  # read before the measure below replaces it
    now = _health.memo("vram", _health.video_memory)
    if not now or now.get("utilise") is None:
        return 0
    if key not in _LOADING:
        _LOADING[key] = now["utilise"]
        if before and before[1] and before[1].get("utilise") is not None and time.monotonic() - before[0] < 60:
            _LOADING[key] = min(now["utilise"], before[1]["utilise"])
    return max(0, int(now["utilise"] - _LOADING[key]))


@route("POST", "/models", CONFIGURATOR)
def install_model(request):
    """Starts the download of a model: {"name": "qwen3:8b"}. Answers at once (202) with the state of the download; `GET
    /models` then follows it."""
    name = request.body.get("name")
    if set(request.body) - {"name"} or not isinstance(name, str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("name"))
    return 202, _download(name, _m.install_model(name))


@route("DELETE", "/models/downloads/{name}", CONFIGURATOR)
def stop_or_forget_download(request):
    """A download of `GET /models` (`downloads`): asked to stop when it runs (202; its state becomes `stopped` once the
    download let go), taken out of the list when it ended (200). Answers the downloads; 404 for a name with none."""
    try:
        running = _m.stop_or_forget_download(request.params["name"]) is not None
    except KeyError:
        raise ApiError(404, "not_found", _t("Aucun téléchargement de ce modèle.")) from None
    return (202 if running else 200), {"downloads": [_download(n, stored) for n, stored in sorted(_m.PULLS.items())]}


@route("GET", "/models/trust", SESSION)
def models_trust(request):
    """`{models: {name: trusted}}`: what the person chose. A model that is not listed is trusted, unless its name says that
    its refusals were removed. One that is not trusted asks before each command, write and connector call (ADR 0059)."""
    return {"models": model_trust.choices()}


@route("PUT", "/models/trust", CONFIGURATOR)
def set_model_trust(request):
    """`{"model": "name", "trusted": true}`: may this model act under the usual rules? Answers what the person chose."""
    body = request.body
    try:
        if set(body) != {"model", "trusted"}:
            raise ValueError(_t("Champs attendus : model, trusted (vrai ou faux)."))
        model_trust.put(body["model"], body["trusted"])
    except ValueError as error:
        raise ApiError(400, "invalid_request", str(error)) from None
    return {"models": model_trust.choices()}


@route("DELETE", "/models/{name}", CONFIGURATOR)
def delete_model(request):
    """Deletes an installed model. The model in use may be deleted: `current` is the one Lutin switched to, or the same
    name when there is no other."""
    with _operations.track("model", request.params["name"], "remove"):  # seen by the activity bar of every screen
        _m.delete_model(request.params["name"])
    return {"deleted": True, "current": str(_m.settings().get("modele") or "")}


# --------------------------------------------------------------------------------------------------------- model upkeep
# What keeps the installed models current (docs/modernization/PARITY.md, item 10): the proposals of the check made at
# launch, or asked now (an update of an installed model, a better model for a role on this machine, an old one replaced
# by a model already installed), the precision variants of an Ollama model and the Ollama library, each judged for THIS
# machine. Nothing is installed or deleted here: the page then calls POST /models or DELETE /models/{name}, and tells
# the proposal what was done.
PROPOSAL_KINDS = {"maj": "update", "nouveau": "new", "obsolete": "obsolete"}
CHECK_SCOPES = {"updates": "maj", "new": "nouveaux", "all": "tout"}


def _fit(fit):
    return None if fit is None else {"level": FIT_LEVELS.get(fit["niveau"], fit["niveau"]), "text": fit["texte"]}


def _proposals_view(found):
    found = found if isinstance(found, dict) else {}
    return {
        "proposals": [
            {
                "key": str(p.get("cle", "")),
                "kind": PROPOSAL_KINDS.get(p.get("type"), "new"),
                "model": str(p.get("modele", "")),
                "role": p.get("role") or None,
                "replaces": p.get("ancien") or None,
                "replaced_by": p.get("remplace_par") or None,
                "size_gb": p.get("go") or None,
                "summary": _t(p.get("phrase") or ""),
                "reason": str(p.get("raison", "")),
            }
            for p in found.get("propositions", [])
            if isinstance(p, dict)
        ],
        "errors": [str(e) for e in found.get("erreurs", [])],
        "checked_at": int(found.get("date") or 0),
        "catalogue": {"absent": "absent", "echec": "failed"}.get(
            found.get("catalogue"), "online" if found.get("catalogue") else None
        ),
    }


@route("GET", "/models/proposals", SESSION)
def model_proposals(request):
    """The proposals found by the last check (at launch, at most once a day, or asked with POST /models/check): read
    from the cache, never the network.
    `{proposals: [{key, kind: update | new | obsolete, model, role, replaces, replaced_by, size_gb, summary, reason}],
    errors, checked_at, catalogue}`."""
    return _proposals_view(_m.read_proposals())


@route("POST", "/models/check", SESSION)
def model_check(request):
    """« Look for updates » (`{"scope": "updates"}`), « look for better models » (`"new"`) or both (`"all"`): now, not
    waiting for the daily check. Answers
    as GET /models/proposals. In strict offline mode only the list shipped with Lutin is compared (said in `errors`).
    409 `not_available` when this
    launch has no checker (tests, terminal)."""
    scope = CHECK_SCOPES.get(str(request.body.get("scope") or "all"))
    if scope is None:
        raise ApiError(
            400,
            "invalid_request",
            _t("Valeur invalide pour « {} » (attendu : {}).").format("scope", ", ".join(CHECK_SCOPES)),
        )
    if _m.MODEL_CHECKER is None:
        raise ApiError(
            409, "not_available", _t("La vérification des modèles n'est pas disponible dans ce mode de lancement.")
        )
    _m.MODEL_CHECKER(scope)
    return _proposals_view(_m.read_proposals())


def _proposal_done(request, apply):
    key = request.params["key"]
    if not any(p.get("cle") == key for p in _m.read_proposals().get("propositions", [])):
        raise ApiError(404, "not_found", _t("Proposition introuvable."))
    _m.handle_proposal(key, apply)
    return _proposals_view(_m.read_proposals())


@route("POST", "/models/proposals/{key}/applied", SESSION)
def model_proposal_applied(request):
    """The proposal was followed (the model installed with POST /models): it leaves the list and, for a role, the model
    becomes the one chosen for it."""
    return _proposal_done(request, True)


@route("DELETE", "/models/proposals/{key}", SESSION)
def model_proposal_dismissed(request):
    """« Do not propose it again » (or « keep it » for an old model): it leaves the list for good."""
    return _proposal_done(request, False)


@route("GET", "/models/variants", SESSION)
def model_variants(request):
    """`?model=qwen3:8b`: the precisions of an Ollama model (q4, q8, fp16…), smallest first, each with its size, whether
    it is `installed`, whether it is
    what the plain name installs (`default`), what it means and its `fit` for this machine. 400 for a name that has no
    variants, 503 when ollama.com
    does not answer, 409 `offline`."""
    from .. import expert_share as _expert_share, model_variants as _variants

    name = request.query.get("model", "")
    try:
        found = _variants.list_variants(name)
    except _offline.OfflineError:
        raise
    except OSError as failed:
        raise ApiError(503, "unreachable", str(failed)) from None
    profile, installed = machine_profile(), set(_m.engine_state()["installes"])
    base = next((m for m in _m._CATALOGUE["modeles"] if m["id"] == name), {})
    engine = _m.current_engine()
    base = base or (_expert_share.of(engine, name) if profile is not None else {})
    return {
        "model": name,
        "default": found["defaut"] and {"name": found["defaut"]["id"], "size_gb": found["defaut"]["go"]},
        "variants": [
            {
                "name": v["id"],
                "precision": v["precision"],
                "size_gb": v["go"],
                "default": bool(v.get("defaut")),
                "installed": v["id"] in installed,
                "meaning": _variants.describe(v["precision"]),
                "fit": _fit(
                    _fit_assistant.verdict(
                        engine, v["go"] * 1e9, base, name, download=v["id"] not in installed, profile=profile
                    )
                    if profile is not None
                    else None
                ),
            }
            for v in found["variantes"]
        ],
    }


@route("GET", "/models/library", SESSION)
def model_library(request):
    """The library of ollama.com: `?q=&order=newest|popular&page=1&capability=tools|vision|thinking&light=1`. Each model
    with its sizes, the ones
    `installed` here, and for each size an estimate of the space it takes and its `fit` for this machine. `more` when
    another page follows. 503 when
    the site does not answer, 409 `offline`."""
    from .. import expert_share as _expert_share, model_discovery as _discovery

    query = request.query
    order = query.get("order", "newest")
    if order not in ("newest", "popular"):
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("order", "newest, popular")
        )
    try:
        found = _discovery.search(
            query.get("q", "")[:100],
            order,
            query.get("page", "1"),
            categorie=query.get("capability", ""),
            leger=query.get("light") == "1",
        )
    except _offline.OfflineError:
        raise
    except OSError as failed:
        raise ApiError(503, "unreachable", str(failed)) from None
    profile, installed = machine_profile(), set(_m.engine_state()["installes"])
    judge = (
        (lambda gb, **more: _fit_assistant.verdict(_m.current_engine(), gb * 1e9, profile=profile, **more))
        if profile is not None
        else (lambda gb, **more: {"niveau": "", "texte": ""})
    )
    models = []
    for item in _expert_share.judged(_m.current_engine(), found["modeles"], judge):
        sizes = [
            {
                "size": size,
                "name": "{}:{}".format(item["nom"], size),
                "installed": "{}:{}".format(item["nom"], size) in installed,
                "estimated_gb": item["evaluations"][size]["go"] if size in item["evaluations"] else None,
                "fit": _fit(item["evaluations"][size]) if profile is not None and size in item["evaluations"] else None,
            }
            for size in item["tailles"]
        ]
        models.append(
            {
                "name": item["nom"],
                "description": item["description"],
                "capabilities": [CAPABILITIES.get(c, c) for c in item["capacites"]],
                "updated": item["maj"],
                "downloads": item["telechargements"],
                "sizes": sizes,
                "installed_plain": item["nom"] in installed or item["nom"] + ":latest" in installed,
            }
        )
    return {"models": models, "more": bool(found["suite"])}


# ---------------------------------------------------------------------------------------------------- machine and guide
# What the guided choice of a model needs (docs/modernization/GUIDED_SETUP.md): the machine in plain figures, the
# catalogue with a verdict for THIS machine, and a recommendation by use. The verdicts come from model_fit and
# model_compat, never from the page; the editorial notes of the catalogue are estimates, not measures (its own warning,
# given back as `disclaimer`).
FIT_LEVELS = _model_sources.FIT_LEVELS
CAPABILITIES = {"outils": "tools", "reflexion": "thinking", "vision": "vision"}
MACHINE_CLASSES = {
    "sans_gpu": "no_gpu",
    "petite": "small",
    "moyenne": "medium",
    "grande": "large",
    "tres_grande": "very_large",
}
RUNS_ON = {"gpu": "gpu", "partiel": "partial", "cpu": "cpu"}
# What a person says they want to do, and the roles of the catalogue that answer it, the best first.
USES = {
    "chat": ("polyvalent", "creatif"),
    "code": ("code", "polyvalent"),
    "documents": ("polyvalent", "vision"),
    "unsure": ("polyvalent", "rapide"),
}
ROLE_IDS = ("polyvalent", "rapide", "creatif", "code", "vision")
ROLES_V1 = _model_sources.ROLES_V1


def models_folder(engine_running):
    """The folder the models go to. When the engine answers it says which one it uses; when it does not, asking it would
    wait for its timeout (2 s, and the first launch is
    exactly that case), so the folder is the one of the configuration, then the usual place."""
    if engine_running:
        return _health.ollama_models_folder()
    from .. import locations

    return Path(
        os.environ.get("OLLAMA_MODELS") or locations.read_models_config() or (Path.home() / ".ollama" / "models")
    )


def machine_profile():
    """The profile of the machine if it is known, else None: the detection (which runs programs) starts in the
    background and is never waited for here."""
    return _model_fit.ready_profile()


@route("GET", "/machine", SESSION)
def machine(request):
    """The machine in figures: `{"detected": false}` while the detection runs (ask again in a second or two), else its
    processor, memory, graphics cards and disks, and the memory Lutin
    would let a model fill (`budget_gb`). `placement`: what the planner works with, in bytes and bytes per second:
    the video memory, the memory and the disk of the models, what each keeps for the rest of the PC (`reserve`), and
    what the person does meanwhile (`use`, "" while they have not said; `uses`: the answers)."""
    profile = machine_profile()
    if profile is None:
        return {"detected": False}
    return {
        "detected": True,
        "system": profile.systeme,
        "architecture": profile.architecture,
        "cpu": profile.cpu,
        "cores": profile.coeurs,
        "ram_gb": profile.ram_go,
        "ram_free_gb": profile.ram_libre_go or None,
        "gpus": [
            {
                "name": gpu.nom,
                "vendor": gpu.fabricant,
                "memory_gb": gpu.vram_go,
                "free_gb": gpu.libre_go or None,
                "integrated": _hardware.integrated_is(gpu),
            }
            for gpu in profile.gpus
        ],
        "disks": [
            {"path": disk.racine, "free_gb": disk.libre_go, "total_gb": disk.total_go} for disk in profile.disques
        ],
        "budget_gb": profile.budget_go(),
        "budget_set_gb": float(_m.settings().get("budget_go") or 0) or None,
        "class": MACHINE_CLASSES.get(profile.classe(), profile.classe()),
        "summary": profile.resume(),
        "placement": _placement_facts(profile),
    }


def _placement_facts(profile):
    engine = _m.current_engine()
    facts = _fit_assistant.machine(profile, _fit_assistant.models_folder(engine))
    cards = [card for card in facts["cards"] if not card["integrated"]]
    return {
        "vram": sum(card["vram_total"] for card in cards),
        "ram": facts["memory"]["total"],
        "ram_speed": facts["memory"]["speed"],
        # Without its path: no screen shows it, and it often holds the name of the person.
        "disk": {key: facts["disk"][key] for key in ("kind", "total", "free", "read_speed")},
        "unified": facts["unified"],
        "use": _fit_assistant.use(),
        "uses": list(_machine_probe.USES),
        "reserve": _fit_assistant.reserve(facts),
        "chosen": sorted(_fit_assistant.chosen_reserve()),
    }


@route("POST", "/machine/disk-speed", CONFIGURATOR)
def machine_disk_speed(request):
    """Measures how fast the disk of the models is read, on one of their files and without the system's cache: about
    five seconds, nothing is written. `{"read_speed": bytes per second}`, null when no file is large enough."""
    return {"read_speed": _fit_assistant.measure_disk(_m.current_engine())}


def _catalog_entry(model, profile, engine, installed):
    # a mixture-of-experts model larger than the card fits only on an engine that keeps its experts in memory
    fit = (
        _fit_assistant.verdict(engine, model["go"] * 1e9, model, download=model["id"] not in installed, profile=profile)
        if profile is not None
        else None
    )
    compatibility = _model_compat.evaluate(model, engine, installed)
    return {
        "id": model["id"],
        "name": _t(model["nom"]),  # the catalogue is written in French: its texts have an English entry, like the rest
        "summary": _t(model["phrase"]),
        "size_gb": model["go"],
        "parameters_b": model["params_b"],
        "active_parameters_b": model["actifs_b"],
        "context_max": model["ctx_max"],
        "capabilities": [CAPABILITIES.get(item, item) for item in model.get("capacites") or []],
        "licence": model["licence"],
        "roles": {ROLES_V1.get(role, role): note for role, note in (model.get("notes") or {}).items()},
        "advanced": bool(model.get("avance")),
        "warning": _t(model.get("avertissement", "")),
        "installed": model["id"] in installed,
        "fit": _fit(fit),
        "compatibility": {
            "compatible": compatibility["compatible"],
            "reasons": compatibility["raisons"],
            "warnings": compatibility["avertissements"],
            "memory_gb": compatibility["memoire_go"],
        },
    }


@route("GET", "/models/catalog", SESSION)
def models_catalog(request):
    """The catalogue with, for each model, a verdict for this machine (`fit`, null until the machine is detected) and
    for the engine in use (`compatibility`).
    The models marked advanced are left out unless `?advanced=1`."""
    profile, engine, state = (
        machine_profile(),
        _m.current_engine(),
        _m.engine_state(),
    )  # the state of the engine once: it waits 2 s when the engine does not answer
    installed = set(state["installes"])
    advanced = request.query.get("advanced") == "1"
    models = [
        _catalog_entry(model, profile, engine, installed)
        for model in _m._CATALOGUE["modeles"]
        if advanced or not model.get("avance")
    ]
    return {"detected": profile is not None, "disclaimer": _m._CATALOGUE.get("avertissement", ""), "models": models}


def _described(role, choice, profile, engine, installed):
    return {
        "role": ROLES_V1.get(role, role),
        "model": _catalog_entry(choice.modele, profile, engine, installed),
        "context_tokens": choice.num_ctx,
        "memory_gb": choice.memoire_go,
        "runs_on": RUNS_ON.get(choice.tient, choice.tient),
    }


def _free_gb(engine_running):
    space = _health.disk_space(models_folder(engine_running))
    return round(space["libre"] / _health.GB, 1) if space else None


@route("GET", "/models/recommendation", SESSION)
def models_recommendation(request):
    """What to download for a use: `?use=chat|code|documents|unsure`. The model that fits this machine and this engine
    best, why, the other fitting choices, and what the download would cost
    in disk space. Nothing is downloaded: the page asks for a confirmation that shows these figures, then calls `POST
    /models`."""
    use = request.query.get("use", "unsure")
    if use not in USES:
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("use", ", ".join(USES))
        )
    profile = machine_profile()
    if profile is None:
        return {"detected": False, "use": use}
    engine, state = _m.current_engine(), _m.engine_state()
    installed = set(state["installes"])
    chosen = _model_compat.roles_for(profile, _m._CATALOGUE, engine, installed)

    main_role = next((role for role in USES[use] if chosen.get(role)), None)
    main = chosen.get(main_role) if main_role else None
    others, seen = [], {main.id} if main else set()
    for role in ROLE_IDS:
        choice = chosen.get(role)
        if choice and choice.id not in seen:
            seen.add(choice.id)
            others.append(_described(role, choice, profile, engine, installed))
    to_download = [main.id] if main and main.id not in installed else []
    free_gb = _free_gb(bool(state["actif"]))
    size_gb = round(main.modele["go"], 1) if to_download else 0.0
    return {
        "detected": True,
        "use": use,
        "recommended": _described(main_role, main, profile, engine, installed) if main else None,
        "alternatives": others,
        "download": {
            "models": to_download,
            "size_gb": size_gb,
            "free_gb": free_gb,
            "fits_on_disk": None if free_gb is None else size_gb <= free_gb,
        },
        "engine": {"id": engine.id, "name": engine.name, "running": bool(state["actif"])},
        "offline": bool(_offline.is_active()),
    }


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _LOADING, _SEEN_LOADED)
_context.register(__name__, CAPABILITIES, keep="a read-only table (the CAPABILITIES changed is agent.ollama's)")
