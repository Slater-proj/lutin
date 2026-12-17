"""The first start: the setup wizard state, its completion, and the speed test of the chosen model."""

from __future__ import annotations

import json
import threading

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import engines
from .. import storage
from ..i18n import t as _t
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


@route("GET", "/setup", SESSION)
def setup(request):
    """`needed`: the guide of the first launch should be shown. `done`: it was finished or skipped. An installation that
    already lived is never `needed`, and a session without the configurator right never gets it: every step of the
    guide (the engine, the model, the end) changes the machine, and such a session could not leave it."""
    state = setup_state()
    if not state["needed"]:
        return state
    if not request.handler._configurator():
        return {**state, "needed": False}
    if not storage.read_json(_setup_path(), {}).get("started"):
        storage.write_atomic(_setup_path(), json.dumps({"started": True}))
    return state


@route("POST", "/setup/complete", CONFIGURATOR)
def complete_setup(request):
    """Records that the guide is over, finished or skipped (`{"skipped": true}`): it is not shown again."""
    if set(request.body) - {"skipped"} or not isinstance(request.body.get("skipped", False), bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("skipped"))
    storage.write_atomic(_setup_path(), json.dumps({"done": True, "skipped": bool(request.body.get("skipped"))}))
    return setup_state()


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
                _t("Le modèle « {} » n'est pas installé : installe-le ou choisis-en un autre en haut à gauche.").format(
                    model
                ),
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
