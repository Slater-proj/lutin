"""What was measured here corrects what is predicted (3.0, E.5, ADR 0056).

The planner predicts a speed from the bytes a token reads and the speed of each memory. A measure of an engine with one
of its models (`engine_metrics`) keeps what was predicted for it at that moment; the gap between the two is the one of
this machine, and it corrects the predictions of the other models of that engine. A model whole on the card and a model
spread over several memories are corrected apart: what slows them is not the same.

A measured model needs no prediction: its own figure is shown. Everything stays on this machine.
"""

import statistics
from pathlib import Path

from . import app_context as _context
from . import engine_metrics
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

# A correction outside this range says that the measure was disturbed, not that the machine is so different.
LEAST, MOST = 0.2, 2.5
# Under this pace (tokens per second) a model measured here is not taken by Lutin on its own.
TOO_SLOW = 3.0

_read = {"stamp": None, "measures": []}


def _measures():
    """The kept measures, oldest first; the file is read again only when it changed (a list asks once per model)."""
    path = Path(_m.DATA) / engine_metrics.FILE
    try:
        stat = path.stat()
    except OSError:
        return []
    stamp = (str(path), stat.st_mtime_ns, stat.st_size)
    if _read["stamp"] != stamp:
        _read.update(stamp=stamp, measures=engine_metrics.load(_m.DATA))
    return _read["measures"]


def _last_ones(engine_id):
    """{model: its last successful measure on this engine}."""
    return {
        one["modele"]: one
        for one in _measures()
        if one.get("moteur") == engine_id and one.get("modele") and one.get("ok") and _positive(one.get("tok_s"))
    }


def _positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def predict(engine, model, context):
    """`{"tok_s", "on_card"}` predicted for a short answer of this installed model, uncorrected; None when nothing can be
    said (the machine or the size of the model is not known)."""
    from . import fit_assistant

    plan = fit_assistant.plan_of_installed(engine, model, context)
    if plan is None or plan["speed"] is None:
        return None
    return {"tok_s": round(plan["speed"][1], 2), "on_card": plan["whole_on_card"]}


def correction(engine_id):
    """{"calibration", "calibration_spread"} for `placement.plan`: measured over predicted, 1 while nothing was measured."""
    ratios = {True: [], False: []}
    for one in _last_ones(engine_id).values():
        predicted = one.get("prevu") if isinstance(one.get("prevu"), dict) else {}
        if _positive(predicted.get("tok_s")):
            ratios[bool(predicted.get("on_card"))].append(one["tok_s"] / predicted["tok_s"])
    card, spread = (
        min(MOST, max(LEAST, statistics.median(ratios[side]))) if ratios[side] else 1.0 for side in (True, False)
    )
    return {"calibration": card, "calibration_spread": spread}


def of_model(engine_id, model):
    """`{"speed", "first_token_s", "when"}` of the last successful measure of this model on this engine, or None."""
    one = _last_ones(engine_id).get(model)
    return one and {"speed": one["tok_s"], "first_token_s": one.get("premier_jeton_s"), "when": one.get("date", "")}


def too_slow(engine_id):
    """The models measured here under `TOO_SLOW`: the router never picks one on its own."""
    return {model for model, one in _last_ones(engine_id).items() if one["tok_s"] < TOO_SLOW}


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _read, initial=True)
