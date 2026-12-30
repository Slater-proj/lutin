"""The first start: the setup wizard state, its completion, and the speed test of the chosen model."""

from __future__ import annotations

import json
import threading

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import embeddings as _embeddings
from .. import engines
from .. import fit_assistant as _fit_assistant
from .. import model_compat as _model_compat
from .. import model_router as _model_router
from .. import offline as _offline
from .. import prepare as _prepare
from .. import storage
from ..i18n import t as _t
from . import local_models as _models
from .routing import ApiError, CONFIGURATOR, SESSION, route
from .. import app_context as _context


# ---------------------------------------------------------------------------------------------------------------- setup
# The guide of the first launch (docs/modernization/GUIDED_SETUP.md): shown after the first installation on a NEW
# machine, never on an installation that already lives. « New » is proven by the absence of everything an installation
# leaves: the flag of this guide, conversations, a settings file, an installed model. An existing installation that is
# only stopped for a moment (its engine does not answer) therefore never sees the guide.
SETUP_FILE = "setup.json"


def _setup_path():
    return _m.DATA / SETUP_FILE


def _has_history():
    """Conversations or a settings file: signs of an installation that has been used. Cheap, and decided before the
    engine is asked."""
    return bool(_m.conv_list()) or (_m.DATA / "reglages.json").is_file()


def setup_state():
    stored = storage.read_json(_setup_path(), {})
    if stored.get("done"):
        return {"done": True, "needed": False, "skipped": bool(stored.get("skipped"))}
    if stored.get("started"):
        # the guide was opened and not finished: the model it chose wrote the settings file, which is not a sign of an
        # older installation, so a reload brings the guide back where the person left it
        return {"done": False, "needed": True, "skipped": False}
    if _has_history():
        return {"done": False, "needed": False, "skipped": False}
    # Nothing proves a past use: the last proof is a model already installed (a machine where Ollama was set up before
    # Lutin).
    return {"done": False, "needed": not _m.engine_state()["installes"], "skipped": False}


# Without the measure of the machine yet: a model of this size answers on an ordinary computer.
ORDINARY_GB = 8


def model_to_adopt():
    """A first launch on a machine where models were installed before Lutin: the default model is rarely one of them, and
    the page would open on « this model is not installed ». The biggest one that this machine carries is proposed, only
    while nothing was ever chosen; its name, or "" when there is nothing to change."""
    if _has_history():
        return ""
    engine = _m.engine_state()
    installed = [name for name in engine["installes"] if not _embeddings.is_search_model(name)]
    if not installed or _m.settings()["modele"] in installed:
        return ""
    profile = _ready_machine()
    budget = profile.budget_go() if profile is not None else ORDINARY_GB
    known = engine.get("tailles") or {}
    catalogue = _m._CATALOGUE.get("modeles") or []
    sized = sorted(((known.get(name) or 0) / 1e9 or _model_router.size_gb(name, catalogue), name) for name in installed)
    return ([name for size, name in sized if size <= budget] or [sized[0][1]])[-1]


@route("GET", "/setup", SESSION)
def setup(request):
    """`needed`: the guide of the first launch should be shown. `done`: it was finished or skipped. `adopt`: a model already
    installed that `POST /setup/adopt` would make the one in use, "" when there is nothing to change. An installation that
    already lived is never `needed`, and a session without the configurator right never gets it: every step of the
    guide (the engine, the model, the end) changes the machine, and such a session could not leave it."""
    state = setup_state()
    if not state["needed"]:
        return {**state, "adopt": "" if state["done"] else model_to_adopt()}
    if not request.handler._configurator():
        return {**state, "needed": False, "adopt": ""}
    if not storage.read_json(_setup_path(), {}).get("started"):
        storage.write_atomic(_setup_path(), json.dumps({"started": True}))
    return {**state, "adopt": ""}


@route("POST", "/setup/adopt", CONFIGURATOR)
def adopt_model(request):
    """Uses the model that `GET /setup` proposes, when it still does. `model`: the one now in use, "" when nothing changed."""
    if request.body:
        raise ApiError(400, "invalid_request", _t("Cette route n'attend aucun champ."))
    chosen = "" if setup_state()["done"] else model_to_adopt()
    if chosen:
        _m.save_settings({"modele": chosen})
    return {"model": chosen}


@route("POST", "/setup/complete", CONFIGURATOR)
def complete_setup(request):
    """Records that the guide is over, finished or skipped (`{"skipped": true}`): it is not shown again."""
    if set(request.body) - {"skipped"} or not isinstance(request.body.get("skipped", False), bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("skipped"))
    storage.write_atomic(_setup_path(), json.dumps({"done": True, "skipped": bool(request.body.get("skipped"))}))
    return setup_state()


# The first launch in one button (`lutin.prepare`): what is proposed is decided here, once, and done only after a yes.
WANTED = ("best", "light", "both")


def _preparation(profile):
    """What « prepare Lutin for me » would do on this machine, and `blocker`, what stops it: `engine` (it cannot be installed
    from here: `engine.reason`), `offline`, `no_model`, or null. The page compares the space left with what is asked for."""
    engine, state = _m.current_engine(), _m.engine_state()
    about, installed = engine.status(), set(state["installes"])
    action = "none" if about["actif"] else "start" if about["installe"] else "install"
    possible = engine.actions().get({"install": "installer", "start": "demarrer"}.get(action)) or {}
    chosen = _model_compat.roles_for(profile, _m._CATALOGUE, engine, installed, easy=True)
    role = next((one for one in _models.USES["unsure"] if chosen.get(one)), "")
    main, fast = chosen.get(role), chosen.get("rapide")
    if engine.id != engines.OLLAMA and not hasattr(engine, "download_from_ollama"):
        main = None  # this engine finds its models itself: the guide shows them, one is picked there
    # A second model is worth its place when the automatic choice would really use it: the rule of the router itself.
    if not main or not fast or fast.id == main.id or main.modele["go"] < fast.modele["go"] * _model_router.FAST_GAIN:
        fast = None
    free = _models._free_gb(bool(about["actif"]))
    missing = bool(main) and main.id not in installed
    offline = _offline.is_active() and (missing or action == "install")
    blocker = None
    if offline:
        blocker = "offline"
    elif action != "none" and not possible.get("possible"):
        blocker = "engine"
    elif not main:
        blocker = "no_model"
    return {
        "engine": {"id": engine.id, "name": engine.name, "action": action, "reason": possible.get("raison") or ""},
        "model": _models._described(role, main, profile, engine, installed) if main else None,
        "fast": _models._described("rapide", fast, profile, engine, installed) if fast else None,
        "free_gb": free,
        "blocker": blocker,
    }


def _ready_machine():
    profile = _models.machine_profile()
    return profile if profile is not None and _fit_assistant.settled() else None


@route("GET", "/setup/prepare", SESSION)
def preparation(request):
    """« Prepare Lutin for me ». `state`: `idle`, `running`, `done`, `failed` or `stopped`; `steps`, in order (`engine`, `fast`
    when it was asked for, `model`, `settings`), each `waiting`, `running`, `done` or `failed` with its `text`, `done` and
    `total`. `plan`, unless it runs or is done: the engine and what it needs, the model that suits this machine, a small
    fast one (null when it is not much smaller), the space left and `blocker`. `detected` is false while the machine is
    still being looked at, its real speeds included: ask again in a second."""
    seen = _prepare.view()
    if seen["state"] in ("running", "done"):
        return {**seen, "detected": True, "plan": None}
    profile = _ready_machine()
    return {**seen, "detected": profile is not None, "plan": _preparation(profile) if profile is not None else None}


@route("POST", "/setup/prepare", CONFIGURATOR)
def start_preparation(request):
    """`{"confirm": true, "models": "best"}` does the whole plan in the background (202): install or start the engine,
    download, choose the model. `models`: `best` (the one of the plan), `light` (the small one alone) or `both`, the small
    one first, and Lutin picks one of the two for each question."""
    body = request.body
    wanted = body.get("models", "best")
    if set(body) - {"confirm", "models"} or not isinstance(body.get("confirm", False), bool) or wanted not in WANTED:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("confirm, models"))
    if not body.get("confirm"):
        raise ApiError(
            400,
            "confirmation_required",
            _t("La préparation installe et télécharge : elle demande une confirmation."),
        )
    if _prepare.running():
        raise ApiError(409, "busy", _t("La préparation est déjà en cours."))
    profile = _ready_machine()
    if profile is None:
        raise ApiError(409, "busy", _t("Lutin regarde encore cette machine : réessaie dans un instant."))
    plan = _preparation(profile)
    if plan["blocker"]:
        raise ApiError(409, "action_impossible", _t("Lutin ne peut pas tout préparer ici : choisis toi-même."))
    main, fast = plan["model"], plan["fast"] if wanted != "best" else None
    if fast and wanted == "light":
        main, fast = fast, None
    models = [("fast", fast), ("model", main)] if fast else [("model", main)]
    size = sum(choice["model"]["size_gb"] for _, choice in models if not choice["model"]["installed"])
    if plan["free_gb"] is not None and plan["free_gb"] < size:
        raise ApiError(409, "no_space", _t("Il n'y a pas assez de place sur le disque pour ces modèles."))
    try:
        _prepare.launch(
            _m.current_engine(),
            [(step, choice["model"]["id"], choice["model"]["name"]) for step, choice in models],
            window=main["context_tokens"],
            router=bool(fast),
        )
    except ValueError as error:
        raise ApiError(409, "busy", str(error)) from None
    return 202, _prepare.view()


@route("DELETE", "/setup/prepare", CONFIGURATOR)
def stop_preparation(request):
    """Stops the preparation; what was downloaded is kept, and starting again goes on from there."""
    return {"stopped": _prepare.stop()}


# A quick speed test, offered at the end of the first launch (a yes/no choice of the person): one short text written by
# the chosen model, and how fast.
SPEED = {"state": "idle", "model": "", "tokens_per_second": None, "level": None, "error": ""}
SPEED_LEVELS = (
    (8, "slow"),
    (15, "fair"),
    (30, "comfortable"),
    (60, "fast"),
)  # tokens per second below each bound; above the last: very_fast


def _speed_level(tokens_per_second):
    for bound, level in SPEED_LEVELS:
        if tokens_per_second < bound:
            return level
    return "very_fast"


def _measure_speed(model):
    from .. import bench
    from ..ollama_client import Ollama

    return bench.Bench(Ollama(_m.OLLAMA), model, 4096, 120).vitesse().get("tok_s")


@route("GET", "/speed-test", SESSION)
def speed_test(request):
    """`state`: `idle`, `running`, `done` or `failed`. `tokens_per_second` and `level` (`slow`, `fair`, `comfortable`,
    `fast`, `very_fast`) once it is done."""
    return dict(SPEED)


@route("POST", "/speed-test", SESSION)
def start_speed_test(request):
    """Starts the test on the model in use (Ollama only for now) and answers at once (202): `GET /speed-test` follows
    it. Refused while an answer is being written: the figure would be wrong."""
    model = str(_m.settings().get("modele") or "")
    with _m.TURNS_LOCK:
        if _m.ACTIVE_TURNS or _m.BENCH["en_cours"]:
            raise ApiError(
                409, "busy", _t("Une réponse ou une mesure est en cours : la mesure serait faussée. Attends sa fin.")
            )
        if SPEED["state"] == "running":
            raise ApiError(409, "busy", _t("Une mesure est déjà en cours."))
        if _m.current_engine().id != engines.OLLAMA:
            raise ApiError(409, "not_supported", _t("Le test de vitesse n'est pas encore proposé avec ce moteur."))
        if model not in _m.ollama_state()["installes"]:
            raise ApiError(
                409,
                "model_missing",
                _t(
                    "Le modèle « {} » n'est pas installé : installe-le ou choisis-en un autre dans le menu des modèles, sous le champ du message."
                ).format(model),
            )
        SPEED.update(state="running", model=model, tokens_per_second=None, level=None, error="")

    def work():
        try:
            measured = _measure_speed(model)
            if measured:
                SPEED.update(state="done", tokens_per_second=measured, level=_speed_level(measured))
            else:
                SPEED.update(state="failed", error=_t("Le moteur n'a rien pu mesurer."))
        except Exception as cause:  # noqa: BLE001  (an engine that fails ends the test, never the application)
            SPEED.update(state="failed", error=str(cause)[:200])

    started = dict(SPEED)  # taken before the thread runs: a very quick test would already be done
    threading.Thread(target=work, daemon=True, name="speed-test").start()
    return 202, started


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, SPEED, initial=True)
