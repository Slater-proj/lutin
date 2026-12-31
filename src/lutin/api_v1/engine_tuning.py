"""The settings of an engine and what measures it: its parameters, the engines and models folders, the measures, the
calibration of the cores, the
advice for a small machine, the benchmark and the comparison of engines."""

from __future__ import annotations

import time

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import engines as _engines
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route
from .configuration import SETTINGS
from .local_models import machine_profile
from .engine_control import _known_engine


# ------------------------------------------------------------------------------------------------------ engine settings
# What the old page set on an engine (docs/modernization/PARITY.md, item 11): its install folder and models folder, the
# OpenAI-compatible server chosen and its ports, llama.cpp's router, models kept, experts on the processor and pinned
# version, an address, a key (never sent back) and a variant; the folder where every engine installs; a speed measure
# per engine and its ranking; Ollama's models folder (analysed, copied, chosen); the calibration of the processor cores
# and the advice for a small machine. All in lutin.llamacpp_engine, lutin.locations, lutin.engine_metrics,
# lutin.calibration and lutin.low_end_mode, shared with the old page. Changing is `configurator`.
ENGINE_SETTINGS = {
    "url": "url",
    "key": "cle",
    "variant": "variante",
    "router": "routeur",
    "models_kept": "modeles_max",
    "cpu_moe_layers": "n_cpu_moe",
    "ngram_speculation": "speculation_ngram",
    "planned_placement": "placement_planifie",
    "expert_search": "recherche_experts",
    "pinned_version": "version_epinglee",
    "cache_type": "type_cache",
    "flash_attention": "attention_flash",
    "install_folder": "dossier",
    "models_folder": "dossier_modeles",
    "server": "serveur",
    "colibri_model": "modele_colibri",
    "colibri_port": "port_colibri",
    "lmstudio_port": "port_lmstudio",
    "exllamav3_port": "port_exllamav3",
}


AUTOMATIC = ("cache_type", "flash_attention")  # « auto » is kept as no choice at all


def _folder_view(info):
    if not info:
        return None
    free = info.get("libre_go") or {}
    models = info.get("modeles") or {}
    return {
        "current": info.get("actuel", ""),
        "proposed": info.get("propose") or None,
        "default": info.get("defaut", ""),
        "custom": bool(info.get("personnalise")),
        "free_gb": {"current": free.get("actuel"), "proposed": free.get("propose"), "default": free.get("defaut")},
        "installed": bool(info.get("installe")),
        "changeable": bool(info.get("modifiable")),
        "models": {
            "current": models.get("actuel", ""),
            "free_gb": models.get("libre_go"),
            "changeable": bool(models.get("modifiable")),
            "custom": bool(models.get("personnalise")),
        }
        if models
        else None,
    }


def _engine_settings_view(engine):
    from .. import llamacpp_engine as _llamacpp

    seen = _llamacpp.settings_view(engine.id)
    advanced = seen.get("avance")
    out = {
        "engine": engine.id,
        "address_changeable": bool(engine.editable_address),
        "url": seen.get("url", ""),
        "key_set": bool(seen.get("cle_definie")),
        "variant": seen.get("variante", "auto"),
        "folder": _folder_view(seen.get("dossier")),
        "server": seen.get("serveur"),
        "advanced": None
        if not advanced
        else {
            "router": advanced["routeur"],
            "router_possible": bool(advanced["routeur_possible"]),
            "models_kept": advanced["modeles_max"],
            "cpu_moe_layers": advanced["n_cpu_moe"],
            "cpu_moe_possible": bool(advanced["n_cpu_moe_possible"]),
            "pinned_version": advanced["version_epinglee"],
            "cache_type": advanced.get("type_cache") or "auto",
            "cache_type_possible": bool(advanced.get("type_cache_possible")),
            "flash_attention": advanced.get("attention_flash") or "auto",
            "flash_attention_possible": bool(advanced.get("attention_flash_possible")),
            "cache_refused": bool(advanced.get("cache_refuse")),
            "planned_placement": bool(advanced.get("placement_planifie", True)),
            "planned_placement_possible": bool(advanced.get("placement_planifie_possible")),
            "expert_search": advanced.get("recherche_experts") or "safe",
            "expert_search_possible": bool(advanced.get("recherche_experts_possible")),
            "ngram_speculation": bool(advanced.get("speculation_ngram", True)),
            "ngram_speculation_possible": bool(advanced.get("speculation_ngram_possible")),
        },
        "managed_installed": seen.get("serveurs_geres"),
    }
    for kind in ("colibri", "lmstudio", "exllamav3"):
        if kind in seen:
            part = seen[kind]
            out[kind] = {
                "port": part.get("port"),
                "installed": bool(part.get("installe")),
                **({"model": part.get("modele"), "model_ok": bool(part.get("modele_ok"))} if kind == "colibri" else {}),
            }
    return out


@route("GET", "/engines/{id}/settings", SESSION)
def engine_settings(request):
    """What can be set on this engine, as it is set: `url`, `key_set` (never the key), `variant`, the install and models
    `folder`, the OpenAI-compatible
    `server` chosen and its ports, and llama.cpp's `advanced` settings."""
    return _engine_settings_view(_known_engine(request.params["id"]))


@route("PATCH", "/engines/{id}/settings", CONFIGURATOR)
def change_engine_settings(request):
    """Any of `url`, `key`, `variant` (auto, cuda, vulkan, cpu, metal), `router`, `models_kept` (1 to 8),
    `cpu_moe_layers` (0 to 512), `pinned_version`
    (« b6500 », "" to follow the latest), `planned_placement` (true: the model goes where the planner says),
    `expert_search` (safe, fast: how a Qwen 4 larger than an NVIDIA card finds its experts on Windows), `install_folder`, `models_folder`, `server`, `colibri_model`, `colibri_port`,
    `lmstudio_port`,
    `exllamav3_port`, `cache_type` (auto, f16, q8_0, q4_0: how the conversation is kept in memory), `flash_attention`
    (auto, on, off); an empty value goes back to the default. A llama.cpp setting stops its server: it counts from the
    next message. 400 with what
    is wrong."""
    from .. import llamacpp_engine as _llamacpp

    if request.params["id"] == "llamacpp":
        _refused_during_tuning()
    engine = _known_engine(request.params["id"])
    unknown = set(request.body) - set(ENGINE_SETTINGS)
    if unknown or not request.body:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(ENGINE_SETTINGS)))
    asked = {name: "" if value == "auto" and name in AUTOMATIC else value for name, value in request.body.items()}
    _llamacpp.apply_settings(engine, {ENGINE_SETTINGS[name]: value for name, value in asked.items()})
    return _engine_settings_view(engine)


def _engines_folder_view():
    from .. import llamacpp_engine as _llamacpp

    seen = _llamacpp.engines_folder_view()
    return {
        "current": seen["actuel"],
        "default": seen["defaut"],
        "proposed": seen["propose"] or None,
        "free_gb": seen["libre_go"],
        "proposed_free_gb": seen["libre_go_propose"],
        "source": {"env": "environment", "reglage": "settings"}.get(seen["source"], "default"),
        "problem": seen["probleme"] or "",
        "docker": bool(seen["docker"]),
        "changeable": bool(seen["modifiable"]),
        "custom": bool(seen["personnalise"]),
        "installed_here": list(seen["installes"]),
        "subfolders": list(seen["sous_dossiers"]),
    }


@route("GET", "/engines/folder", SESSION)
def engines_folder(request):
    """The folder where every engine installs (one subfolder each): where it is, the default, a proposal on a roomier
    disk, the free space, and the
    engines installed there (the folder changes only once they are uninstalled)."""
    return _engines_folder_view()


@route("PATCH", "/engines/folder", CONFIGURATOR)
def change_engines_folder(request):
    """{"path": "D:/IA/engines"} ("" goes back to the default). Nothing is moved: 400 while an engine is installed in
    the current folder."""
    from .. import llamacpp_engine as _llamacpp

    if set(request.body) != {"path"} or not isinstance(request.body["path"], str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("path"))
    _llamacpp.set_engines_folder(request.body["path"])
    return _engines_folder_view()


def _engine_measure(entry):
    from .. import measured_speed

    return {
        "engine": entry.get("moteur", ""),
        "name": entry.get("nom", ""),
        "model": entry.get("modele", ""),
        "date": entry.get("date", ""),
        "mode": entry.get("mode", ""),
        "tokens_per_s": entry.get("tok_s"),
        "first_token_s": entry.get("premier_jeton_s"),
        "load_s": entry.get("charge_s"),
        "reading_tokens_per_s": entry.get("lecture_tok_s"),
        "reading": measured_speed.long_reading(entry),
        "ram_bytes": entry.get("ram"),
        "vram_bytes": entry.get("vram"),
        "least_free": measured_speed.tightest(entry),
        "version": entry.get("version", ""),
        "rank": entry.get("rang"),
    }


@route("GET", "/engines/measures", SESSION)
def engines_measures(request):
    """What each engine gave here: the last successful measure of each (engine, model), the fastest first; the
    `candidates` that can be measured now
    (an engine running, its models); a measure `running`."""
    from .. import engine_metrics as _metrics

    seen = _metrics.view(_m.DATA, dict(_engines.ENGINES), _m.settings())
    state = seen["etat"]
    return {
        "running": bool(state["en_cours"]),
        "measuring": {"engine": state["moteur"], "model": state["modele"]} if state["en_cours"] else None,
        "error": state["erreur"],
        "ranking": [_engine_measure(entry) for entry in seen["classement"]],
        "count": seen["nombre"],
        "candidates": [
            {"engine": c["moteur"], "name": c["nom"], "model": c["modele"], "models": c["modeles"]}
            for c in seen["candidats"]
        ],
    }


# ------------------------------------------------------------------------------------- llama.cpp: experts placement
# 2.1 (lutin.llamacpp_tuning): for a mixture-of-experts model, measure where its experts are fastest on this machine and
# propose the setting `cpu_moe_layers` of llama.cpp (applied by the person with PATCH /engines/llamacpp/settings).
TUNING_STATES = {"": "idle", "en cours": "running", "fini": "done", "arrete": "stopped"}


def _refused_during_tuning():
    """409 `busy` while the search for the best llama.cpp setting runs: a measure competes with it for the graphics card,
    a llama.cpp setting stops its server under a trial."""
    from .. import llamacpp_tuning as _tuning

    if _tuning.running():
        raise ApiError(
            409,
            "busy",
            _t("Lutin cherche le meilleur réglage de llama.cpp : attends la fin de la recherche, ou arrête-la."),
        )


def _tuning_view():
    from .. import llamacpp_tuning as _tuning

    state = _tuning.view()
    if state["genre"] != "experts":  # the search of the options has its own route, below
        state = _tuning._blank()
    return {
        "state": TUNING_STATES.get(state["etat"], state["etat"]),
        "model": state["modele"],
        "layers": state["couches"],
        "current": state["actuel"],
        "trials": [
            {"cpu_moe_layers": t["n_cpu_moe"], "tokens_per_s": t["vitesse"], "error": t["erreur"]}
            for t in state["essais"]
        ],
        "best": state["meilleur"],
        "advice": state["conseil"],
    }


@route("GET", "/engines/llamacpp/tuning", SESSION)
def llamacpp_tuning_state(request):
    """The search for the best placement of a mixture-of-experts model's experts: `state` (idle, running, done,
    stopped), the `model`, its `layers`, the `current` setting, each `trial` ({cpu_moe_layers, tokens_per_s, error}),
    the `best` setting to propose (null: keep the current one) and the `advice` in words."""
    return _tuning_view()


@route("GET", "/engines/llamacpp/tuning/models", SESSION)
def llamacpp_tuning_models(request):
    """The installed llama.cpp models, each with `experts`: true for a mixture-of-experts model, the only ones the search
    can work on (read in their headers, nothing starts). Empty for an external server."""
    from .. import llamacpp_tuning as _tuning

    engine = _known_engine("llamacpp")
    return {"models": [{"name": name, "experts": experts} for name, experts in _tuning.candidates(engine)]}


@route("POST", "/engines/llamacpp/tuning", CONFIGURATOR)
def llamacpp_tuning_start(request):
    """`{"model": "..."}` starts the search in the background (202), `{"stop": true}` asks it to stop after the setting
    being measured. 400 when it cannot run for this model (the message says why: not an experts model, external server,
    router mode, old llama-server), 409 `busy` during an answer, a measure or another search. While it runs (a few minutes) an answer is
    refused with a message that says why, until the search ends or is stopped; nothing is applied."""
    from .. import engine_metrics as _metrics
    from .. import llamacpp_tuning as _tuning
    from ..llamacpp_engine import EngineError

    body = request.body
    if body == {"stop": True}:
        _tuning.stop()
        return _tuning_view()
    if set(body) != {"model"} or not isinstance(body["model"], str) or not body["model"].strip():
        raise ApiError(400, "invalid_request", _t("Attendu : {}.").format('{"model": "…"} | {"stop": true}'))
    engine = _known_engine("llamacpp")
    busy = lambda: bool(_m.ACTIVE_TURNS or _metrics.STATE["en_cours"] or _m.BENCH["en_cours"])  # noqa: E731
    try:
        _tuning.check(engine, body["model"])
        if busy() or _tuning.view()["etat"] == "en cours":
            raise ApiError(409, "busy", _t("Une réponse, une mesure ou une recherche est en cours : attends sa fin."))
        _tuning.start(engine, body["model"], busy)
    except (_tuning.TuningError, EngineError) as error:
        raise ApiError(400, "invalid_request", str(error)) from None
    return 202, _tuning_view()


def draft_words(value):
    """The most words a draft model guesses at once, as asked (None: llama.cpp decides); 400 when it is not 1 to 16."""
    from .. import llamacpp_sweep as _sweep

    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= _sweep.DRAFT_WORDS:
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("words", "1…16")
        )
    return value


def _sweep_view():
    from .. import llamacpp_sweep as _sweep
    from .. import llamacpp_tuning as _tuning

    state = _tuning.view()
    if state["genre"] != "options":
        state = _tuning._blank()
    engine = _known_engine("llamacpp")

    def figures(entry):
        return {"writing": entry.get("ecriture"), "reading": entry.get("lecture")}

    def options(entry):
        return {
            "batch": entry.get("ubatch"),
            "guess_ahead": bool(entry.get("mtp")),
            "cpu_share": entry.get("partage"),
            "draft": entry.get("brouillon") or "",
        }

    best = state["meilleur"]
    return {
        "state": TUNING_STATES.get(state["etat"], state["etat"]),
        "model": state["modele"],
        "seconds": round(time.time() - state["debut"]) if state["etat"] == "en cours" else 0,
        "budget_s": _sweep.BUDGET_S,
        "trials": [
            {
                **options(t["options"]),
                **figures(t),
                "least_free": {"ram": t.get("ram_libre"), "vram": t.get("vram_libre")},
                "error": t["erreur"],
                "kept": t["garde"],
            }
            for t in state["essais"]
        ],
        "best": best
        and {**options(best["options"]), "before": figures(best["avant"]), "after": figures(best["apres"])},
        "advice": state["conseil"],
        "kept": {
            name: {
                **options(entry),
                "before": figures(entry.get("avant") or {}),
                "after": figures(entry.get("apres") or {}),
                "date": entry.get("date", ""),
                "in_use": _sweep.in_use(engine, name),
            }
            for name, entry in ({} if engine.is_external() else _sweep.options_kept(engine)).items()
        },
    }


@route("GET", "/engines/llamacpp/sweep", SESSION)
def llamacpp_sweep_state(request):
    """« Optimise »: the search of the options of one model on llama.cpp (how much is read at once, the words guessed ahead).
    `state` (idle, running, done, stopped), the `model`, the `seconds` spent of `budget_s`, each trial (`batch`,
    `guess_ahead`, `cpu_share`, the share of the experts missing from the card that the processor computes, `draft`, the small model that guesses the words, `writing` and `reading` in tokens/s, `least_free` bytes, `error`, `kept`), what is proposed (`best`, with
    `before` and `after`), the `advice` in words, and the options `kept` per model
    (`in_use`: false in router mode, or when the server refused to start with them)."""
    return _sweep_view()


@route("POST", "/engines/llamacpp/sweep", CONFIGURATOR)
def llamacpp_sweep_start(request):
    """`{"model": "..."}` starts the search in the background (202, five minutes at most plus the trial under way),
    with `"draft": "small model"` (and `"words"`, 1 to 16, the most guessed at once) that draft model alone is tried, kept if
    the answers come faster and taken away otherwise; `{"stop": true}` ends it after that trial, `{"apply": true}` keeps what it proposes for its model, `{"forget": "model"}`
    goes back to Lutin's own settings. 400 when it cannot run (the message says why), 409 `busy` during an answer, a measure
    or another search. Answers are refused with a message while it runs."""
    from .. import engine_metrics as _metrics
    from .. import llamacpp_sweep as _sweep
    from .. import llamacpp_tuning as _tuning
    from ..llamacpp_engine import EngineError

    body = request.body
    engine = _known_engine("llamacpp")
    if body == {"stop": True}:
        _tuning.stop()
        return _sweep_view()
    draft, words = body.get("draft"), body.get("words")
    asked = body.get("model", body.get("forget"))
    texts = isinstance(asked, str) and asked.strip() and (draft is None or (isinstance(draft, str) and draft.strip()))
    if not (
        body == {"apply": True}
        or (texts and set(body) in ({"model"}, {"forget"}, {"model", "draft"}, {"model", "draft", "words"}))
    ):
        raise ApiError(
            400,
            "invalid_request",
            _t("Attendu : {}.").format('{"model": "…"} | {"stop": true} | {"apply": true} | {"forget": "…"}'),
        )
    busy = lambda: bool(_m.ACTIVE_TURNS or _metrics.STATE["en_cours"] or _m.BENCH["en_cours"])  # noqa: E731
    try:
        if "model" in body and not draft:
            _sweep.check(engine, asked)
        if busy() or _tuning.running():
            raise ApiError(409, "busy", _t("Une réponse, une mesure ou une recherche est en cours : attends sa fin."))
        if "model" in body:
            _sweep.start(engine, asked, busy, *((draft, draft_words(words)) if draft else ()))
            return 202, _sweep_view()
        if "apply" in body:
            _sweep.apply(engine)
        else:
            _sweep.forget(engine, asked)
    except (_tuning.TuningError, EngineError) as error:
        raise ApiError(400, "invalid_request", str(error)) from None
    return _sweep_view()


@route("POST", "/engines/{id}/measure", CONFIGURATOR)
def engine_measure(request):
    """{"model": "...", "mode": "quick" | "deep"}: measures this engine with one of its models (load, first token,
    speed, memory), in the background.
    202; GET /engines/measures follows it. 409 `busy` during an answer or another measure, 400 when the engine is
    stopped or lacks the model."""
    from .. import engine_bench as _engine_bench
    from .. import engine_metrics as _metrics
    from .. import measured_speed as _measured_speed

    _refused_during_tuning()
    engine = _known_engine(request.params["id"])
    model = str(request.body.get("model") or "")
    mode = COMPARISON_MODES.get(str(request.body.get("mode") or "quick"))
    if not model or mode is None:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("model, mode"))
    if _m.ACTIVE_TURNS or _metrics.STATE["en_cours"]:
        raise ApiError(409, "busy", _t("Une réponse ou une autre mesure est en cours : attends sa fin."))
    _metrics.launch(
        _m.DATA,
        engine,
        model,
        mode,
        memoire=lambda: _engine_bench.memory_of_engine(engine.id, model),
        prevision=lambda context: _measured_speed.predict(engine, model, context),
        machine=_measured_speed.today,
    )
    return 202, {"started": True}


def _limits_view(engine, model):
    from .. import engine_metrics as _metrics
    from .. import model_limits as _limits

    entry, progress = _limits.of_model(engine.id, model), _limits.PROGRESS
    mine = progress["moteur"] == engine.id and progress["modele"] == model
    running = mine and _metrics.STATE["en_cours"] and not progress["termine"]

    def trials(kept):
        return [{"tokens": t["jetons"], "found": t["trouves"], "seconds": t["s"]} for t in kept]

    thinking = (entry or {}).get("reflexion")
    return {
        "running": running,
        "busy": bool(_metrics.STATE["en_cours"]),
        "step": {"longueur": "length", "reflexion": "thinking"}.get(progress["etape"], "") if running else "",
        "trials": trials(progress["essais"]) if running else [],
        "error": _metrics.STATE["erreur"] if mine and not running else "",
        "sizes": list(_limits.SIZES),
        "codes": len(_limits.CODES),
        "measure": entry
        and {
            "date": entry.get("date", ""),
            "trials": trials(entry.get("essais") or []),
            "window": entry.get("fenetre"),
            "ignored": entry.get("ignore") is True,
            "thinking": thinking
            and {
                "questions": thinking["questions"],
                "without": {"right": thinking["sans"], "seconds": thinking["sans_s"]},
                "with": {"right": thinking["avec"], "seconds": thinking["avec_s"]},
                "advised": _limits.verdict(thinking),
            },
            "advice": _limits.advice(entry),
        },
        "thinking_default": bool(_m.settings().get("reflexion")),
    }


@route("GET", "/engines/{id}/limits", SESSION)
def engine_limits(request):
    """How far one model really follows here: `?model=` gives `{running, busy, step, trials, error, sizes, codes, measure,
    thinking_default}`. A trial: a text of `tokens` that hides `codes` codes, how many it `found`. `measure.window`: the
    conversation of this model is kept to it (null: no limit was found), unless `ignored`; `measure.thinking`: right
    answers and seconds with and without, and what is `advised` (`on`, `off` or empty)."""
    engine, model = _known_engine(request.params["id"]), request.query.get("model", "").strip()[:200]
    if not model:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("model"))
    return _limits_view(engine, model)


@route("POST", "/engines/{id}/limits", CONFIGURATOR)
def engine_limits_change(request):
    """`{"model": "..."}` measures in the background how far this model follows and whether thinking helps it (202, a few
    minutes); `{"model", "stop": true}` ends it, nothing is kept; `{"model", "ignore": true | false}` stops or resumes
    keeping its conversations to the measured length (404 `not_found` without a measure). 409 `busy` during an answer or
    another measure."""
    from .. import engine_metrics as _metrics
    from .. import model_limits as _limits
    from ..agent import context as _context_window

    engine, body = _known_engine(request.params["id"]), request.body
    model = body.get("model")
    if (
        not (isinstance(model, str) and model.strip())
        or set(body) not in ({"model"}, {"model", "stop"}, {"model", "ignore"})
        or not all(isinstance(body.get(name, False), bool) for name in ("stop", "ignore"))
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("model, stop, ignore"))
    if body.get("stop"):
        _limits.stop()
        return _limits_view(engine, model)
    if "ignore" in body:
        try:
            _limits.ignore(engine.id, model, body["ignore"])
        except LookupError:
            raise ApiError(404, "not_found", _t("Ce modèle n'a pas encore été mesuré.")) from None
        return _limits_view(engine, model)
    _refused_during_tuning()
    if _m.ACTIVE_TURNS or _metrics.STATE["en_cours"]:
        raise ApiError(409, "busy", _t("Une réponse ou une autre mesure est en cours : attends sa fin."))
    r = dict(_m.settings(), moteur=engine.id, modele=model, machine="")
    window = _context_window.effective_window(r, measured=False)[0]
    try:
        _limits.launch(engine, model, window, "thinking" in (engine.model_capabilities(model) or ()))
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None
    return 202, _limits_view(engine, model)


def _models_folder_view():
    from .. import locations as _locations

    gauge = _locations.models_gauge() or {}
    return {
        "current": str(_locations.models_folder()),
        "chosen": _locations.read_models_config() or None,
        "free_bytes": gauge.get("libre"),
        "total_bytes": gauge.get("total"),
        "copy": {
            "state": {"": "idle", "en cours": "running", "fini": "done", "erreur": "failed"}.get(
                _locations.COPY.get("etat", ""), _locations.COPY.get("etat", "")
            ),
            "done_bytes": _locations.COPY.get("fait", 0),
            "total_bytes": _locations.COPY.get("total", 0),
            "file": _locations.COPY.get("fichier", ""),
            "error": _locations.COPY.get("erreur", ""),
            "target": _locations.COPY.get("cible", ""),
        },
    }


@route("GET", "/models/folder", SESSION)
def models_folder_state(request):
    """Where Ollama keeps its models, the folder chosen in Lutin's settings, the free space of its disk, and a copy to a
    new folder running or ended."""
    return _models_folder_view()


@route("POST", "/models/folder/analysis", CONFIGURATOR)
def models_folder_analysis(request):
    """{"path"}: what to know before using it for the models: on the network or local, its speed, its free space, models
    already there, and the size
    of the models to copy from the current folder."""
    from .. import locations as _locations

    seen = _locations.analyze_folder(str(request.body.get("path") or ""))
    return {
        "path": seen["chemin"],
        "network": bool(seen["reseau"]),
        "speed": seen.get("debit"),
        "warnings": list(seen.get("avertissements") or []),
        "free_bytes": seen.get("libre"),
        "exists": bool(seen["existe"]),
        "models_here": bool(seen["modeles_ici"]),
        "source": seen["source"],
        "source_exists": bool(seen["source_existe"]),
        "source_bytes": seen["source_octets"],
    }


@route("POST", "/models/folder/copy", CONFIGURATOR)
def models_folder_copy(request):
    """{"path"}: copies the models already downloaded to that folder, in the background (GET /models/folder follows it).
    The source is never deleted;
    a file already copied is skipped. 400 when there is not enough room, or the folder is the current one or inside it."""
    from .. import locations as _locations

    _locations.copy_models(str(request.body.get("path") or ""))
    return 202, _models_folder_view()


@route("PATCH", "/models/folder", CONFIGURATOR)
def change_models_folder(request):
    """{"path"}: Ollama's models folder from now on (Lutin's settings, the user variable of Windows). Nothing is moved;
    Ollama uses it once restarted
    (POST /models/folder/restart-ollama)."""
    from .. import locations as _locations

    if set(request.body) != {"path"} or not isinstance(request.body["path"], str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("path"))
    _locations.set_models_folder(request.body["path"])
    return _models_folder_view()


@route("POST", "/models/folder/restart-ollama", CONFIGURATOR)
def models_folder_restart(request):
    """Stops then starts Ollama with the models folder chosen. The models in memory are lost (loaded again at the next
    question). 409 during an answer."""
    if _m.ACTIVE_TURNS:
        raise ApiError(409, "turn_running", _t("Une réponse est en cours : attends la fin avant de redémarrer Ollama."))
    return {"message": _m.restart_ollama()}


def _calibration_view():
    from .. import calibration as _calibration

    seen = _calibration.state()
    return {
        "running": bool(seen["en_cours"]),
        "step": seen["etape"],
        "error": seen["erreur"],
        "model": seen["modele"],
        "date": seen["date"],
        "advised_threads": seen["recommande"],
        "results": [{"threads": r.get("fils"), "tokens_per_s": r.get("tok_s")} for r in seen["resultats"] or []],
        "current_threads": _m.settings().get("num_thread"),
        # why it cannot run with the engine of this machine ("" when it can): the page says it instead of offering it
        "unavailable": _calibration.unavailable(),
    }


@route("GET", "/calibration", SESSION)
def calibration_state(request):
    """The calibration of the processor cores: the speed measured with a third, half, two thirds and all of them, the
    number advised (the smallest within
    a few percent of the best) and the one in use (`current_threads`, null: chosen by the engine)."""
    return _calibration_view()


@route("POST", "/calibration", CONFIGURATOR)
def calibration_start(request):
    """Starts the calibration with the model in use (a few minutes; nothing else should run). 202."""
    from .. import calibration as _calibration

    _refused_during_tuning()

    _calibration.start()
    return 202, _calibration_view()


@route("DELETE", "/calibration", CONFIGURATOR)
def calibration_cancel(request):
    """Stops the calibration in progress and answers its state."""
    from .. import calibration as _calibration

    _calibration.cancel()
    return _calibration_view()


@route("POST", "/calibration/apply", CONFIGURATOR)
def calibration_apply(request):
    """Uses the number of cores advised (the setting `num_thread`)."""
    from .. import calibration as _calibration

    _calibration.apply()
    return _calibration_view()


@route("GET", "/machine/advice", SESSION)
def machine_advice(request):
    """For a small machine: the settings worth changing (`{setting, current, advised, text}`), empty when it is not
    small or they already suit it;
    `dismissed` when the person asked not to be advised again."""
    from .. import low_end_mode as _low_end

    profile = machine_profile()
    advice = _low_end.advice(profile, _m.settings()) if profile is not None else []
    names = {stored: name for name, (stored, _kind) in SETTINGS.items()}
    return {
        "advice": [
            {
                "setting": names.get(a["cle"], a["cle"]),
                "current": a["actuel"],
                "advised": a["conseille"],
                "text": a["texte"],
            }
            for a in advice
        ],
        "dismissed": _m.settings().get("conseil_machine") is False,
    }


@route("POST", "/machine/advice/apply", CONFIGURATOR)
def machine_advice_apply(request):
    """Follows the advice: the settings listed are changed. Answers `{applied}` (setting: value)."""
    from .. import low_end_mode as _low_end

    changes = _low_end.apply(machine_profile(), _m.settings()) if machine_profile() is not None else {}
    if changes:
        _m.save_settings(changes)
    names = {stored: name for name, (stored, _kind) in SETTINGS.items()}
    return {"applied": {names.get(key, key): value for key, value in changes.items()}}


@route("POST", "/machine/advice/dismiss", CONFIGURATOR)
def machine_advice_dismiss(request):
    """« Do not advise me again »."""
    _m.save_settings({"conseil_machine": False})
    return {"dismissed": True}


# ------------------------------------------------------------------------------------------------------------- measures
# The bench of the models (lutin.bench: speed, then tools, code, French and instructions, each question kept with its
# result) and the comparison of the engines on one model (lutin.engine_bench). One measure at a time: two would distort
# each other. Measuring a model is `session`, as on the old page; comparing engines starts and stops engines, so it is
# `configurator`.
BENCH_TESTS = {"outils": "tools", "code": "code", "francais": "french", "consignes": "instructions"}
BENCH_GRADES = {"code": "code", "creatif": "creative", "polyvalent": "general", "rapide": "fast"}
BENCH_KINDS = dict(BENCH_TESTS, vitesse="speed")
COMPARISON_MODES = {"quick": "rapide", "deep": "approfondi"}


def _bench_measure(measure):
    results = measure.get("resultats") or {}
    speed = results.get("vitesse") or {}
    return {
        "model": measure.get("modele", ""),
        "date": str(measure.get("date", "")),
        "complete": bool(measure.get("complet")),
        "machine": str(measure.get("machine", "")),
        "engine": (measure.get("moteur") or {}).get("id") or None,
        "error": str(measure.get("erreur") or ""),
        "speed": {
            "tokens_per_s": speed.get("tok_s"),
            "load_s": speed.get("charge_s"),
            "reading_tokens_per_s": speed.get("lecture_tok_s"),
        }
        if speed
        else None,
        "tests": {
            english: {
                "points": results[french]["points"],
                "out_of": results[french]["sur"],
                "details": [{"test": d["test"], "ok": bool(d["ok"])} for d in results[french].get("details", [])],
            }
            for french, english in BENCH_TESTS.items()
            if isinstance(results.get(french), dict)
        },
        "grades": {BENCH_GRADES.get(k, k): v for k, v in (measure.get("notes") or {}).items()},
    }


@route("GET", "/bench", SESSION)
def bench_state(request):
    """The bench of the models: the one `running` (or ""), its `step`, the `queue` of a series, the last `error`, the
    last `results` of each model
    measured, the `regressions` (the last measure clearly worse than the one before, and whether the engine changed in
    between) and the `history`
    (the last six measures of each model)."""
    from .. import bench as _bench

    path = _m.bench_path()
    return {
        "running": _m.BENCH["en_cours"],
        "step": _m.BENCH["etape"],
        "queue": list(_m.BENCH.get("file") or []),
        "error": _m.BENCH["erreur"],
        "results": [
            _bench_measure(m)
            for m in sorted(_bench.read(path).values(), key=lambda m: str(m.get("modele", "")))
            if isinstance(m, dict)
        ],
        "regressions": [
            {
                "model": r["modele"],
                "kind": BENCH_KINDS.get(r["genre"], r["genre"]),
                "before": r["avant"],
                "after": r["apres"],
                "engine_changed": bool(r["moteur_change"]),
            }
            for r in _bench.regressions(path)
        ],
        "history": [
            {
                "model": model,
                "measures": [
                    {
                        "date": x.get("date", ""),
                        "tokens_per_s": x.get("tok_s"),
                        "tests": {BENCH_TESTS.get(k, k): v for k, v in (x.get("epreuves") or {}).items()},
                    }
                    for x in measures[-6:]
                ],
            }
            for model, measures in sorted(_bench.read_history(path).items())
        ],
    }


@route("POST", "/bench", SESSION)
def bench_start(request):
    """Measures `{"models": [...], "quick": false}` one after the other (1 to 8 installed models; `quick`: the speed
    only, about 20 s each). Answers at
    once (202); GET /bench follows it. 409 `busy` while an answer or another measure runs, 400 for a model that is not
    installed."""
    _refused_during_tuning()
    names = request.body.get("models")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise ApiError(400, "invalid_request", _t("Choisis au moins un modèle installé."))
    if _m.ACTIVE_TURNS or _m.BENCH["en_cours"]:
        raise ApiError(409, "busy", _t("Une réponse ou une autre mesure est en cours : attends sa fin."))
    started = _m.start_bench_series(names[:8], bool(request.body.get("quick")))
    return 202, {"models": started["modeles"]}


def _comparison_view():
    from .. import engine_bench as _engine_bench

    seen = _engine_bench.view(
        _m.DATA, _m.settings()["modele"], _engines.CONTEXT["profil"](), _engines.CONTEXT["en_docker"]()
    )
    result, advice = seen["resultat"], seen["recommandation"] or {}
    return {
        "model": seen["modele"],
        "outdated": bool(seen["a_refaire"]),
        "comparable": int(seen["comparables"]),
        "availability": [
            {"name": a["nom"], "reason": a["raison"], "model": a["modele"]} for a in seen["disponibilite"]
        ],
        "running": bool(seen["en_cours"]),
        "step": seen["etape"],
        "error": seen["erreur"],
        "recommendation": {
            "engine": advice.get("moteur"),
            "name": advice.get("nom", ""),
            "source": advice.get("source", ""),
            "reason": advice.get("raison", ""),
            "limits": list(advice.get("limites") or []),
        }
        if advice
        else None,
        "result": None
        if not result
        else {
            "date": result.get("date", ""),
            "mode": {v: k for k, v in COMPARISON_MODES.items()}.get(result.get("mode"), result.get("mode")),
            "machine": result.get("machine", ""),
            "engines": [
                {
                    "id": e["id"],
                    "name": e["nom"],
                    "model": e["modele"],
                    "version": e["version"],
                    "ok": bool(e["ok"]),
                    "passes": e["passes"],
                    "errors": list(e["erreurs"]),
                    "load_s": e["charge_s"],
                    "first_token_s": e["premier_jeton_s"],
                    "tokens_per_s": e["tok_s"],
                    "reading_tokens_per_s": e["lecture_tok_s"],
                    "ram_bytes": e["ram"],
                    "vram_bytes": e["vram"],
                }
                for e in result.get("moteurs", [])
            ],
            "skipped": [{"id": i["id"], "name": i["nom"], "reason": i["raison"]} for i in result.get("ignores", [])],
        },
    }


@route("GET", "/engines/comparison", SESSION)
def engines_comparison(request):
    """The comparison of the engines on the model in use: the last `result` (each engine's load time, first token, speed
    and memory) and whether it is
    `outdated` (the hardware or an engine version changed), the `recommendation` and its reason, which engines are
    `comparable` now and why the
    others are not (`availability`), and a comparison `running`."""
    return _comparison_view()


@route("POST", "/engines/comparison", CONFIGURATOR)
def engines_comparison_start(request):
    """`{"mode": "quick" | "deep"}`: compares the engines ready for the model in use (it starts and frees engines, one
    at a time). Answers 202 at once.
    409 `busy` (a comparison or an answer running), 400 when fewer than two engines can run this model."""
    from .. import engine_bench as _engine_bench

    _refused_during_tuning()
    mode = COMPARISON_MODES.get(str(request.body.get("mode") or "quick"))
    if mode is None:
        raise ApiError(
            400,
            "invalid_request",
            _t("Valeur invalide pour « {} » (attendu : {}).").format("mode", ", ".join(COMPARISON_MODES)),
        )
    if _m.ACTIVE_TURNS or _engine_bench.STATE["en_cours"]:
        raise ApiError(409, "busy", _t("Une réponse ou une autre mesure est en cours : attends sa fin."))
    _engine_bench.launch(_m.settings()["modele"], mode, _m.DATA, _engines.CONTEXT["profil"]())
    return 202, _comparison_view()
