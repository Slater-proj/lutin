"""What was measured here corrects what is predicted (3.0, E.5, ADR 0056).

The planner predicts a speed from the bytes a token reads and the speed of each memory. A measure of an engine with one
of its models (`engine_metrics`) keeps what was predicted for it at that moment; the gap between the two is the one of
this machine, and it corrects the predictions of the other models of that engine. A model whole on the card and a model
spread over several memories are corrected apart: what slows them is not the same.

A measured model needs no prediction: its own figure is shown. Everything stays on this machine.

The ordinary answers are a measure too: a model never measured on the Measures screen shows the middle of its last ones
(`saw`), and corrects the predictions in the same way. A large model was promised twice what it gave, answer after answer,
because only that screen was read.
"""

import json
import statistics
import threading
import time
from pathlib import Path

from . import app_context as _context
from . import engine_metrics, storage
from .i18n import t as _t
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

# A correction outside this range says that the measure was disturbed, not that the machine is so different.
LEAST, MOST = 0.2, 2.5
# Under this pace (tokens per second) a model measured here is not taken by Lutin on its own.
TOO_SLOW = 3.0
# Under this share of the pace before an update, the update is blamed: two measures of the same thing differ by less.
CLEARLY = 0.7

_read = {"stamp": None, "measures": []}


def _measures():
    """The kept measures, oldest first; the file is read again only when it changed (a list asks once per model)."""
    path = Path(_m.DATA) / engine_metrics.FILE
    try:
        stat = path.stat()
    except OSError:
        return []
    # the identity too: two measures written within one clock tick can have the same date and the same size
    stamp = (str(path), stat.st_mtime_ns, stat.st_size, stat.st_ino)
    if _read["stamp"] != stamp:
        _read.update(stamp=stamp, measures=engine_metrics.load(_m.DATA))
    return _read["measures"]


SEEN = "turn_speeds.json"
SEEN_LEAST = 60  # tokens of an answer whose pace says something
SEEN_KEPT = 9  # the last answers kept per model: the middle one follows an update within a few answers
SEEN_MODELS = 60
_seen_lock = threading.Lock()


def saw(engine, model, tok_s, tokens, context):
    """Keep the pace of an answer this engine of this machine has just written."""
    if not _positive(tok_s) or tokens < SEEN_LEAST:
        return
    path = Path(_m.DATA) / SEEN
    with _seen_lock:
        stored = storage.read_json(path, None)
        stored = stored if isinstance(stored, dict) else {}
        key = engine.id + "|" + str(model)
        one = stored.pop(key, None)
        one = one if isinstance(one, dict) and isinstance(one.get("last"), list) else {"last": []}
        if not one.get("prevu"):
            one["prevu"], one["machine"] = predict(engine, model, context), today()
        one["last"] = [*(v for v in one["last"] if _positive(v)), round(float(tok_s), 1)][-SEEN_KEPT:]
        one["date"] = time.strftime("%Y-%m-%d %H:%M")
        stored[key] = one  # the last used at the end: the oldest leave first
        _m.write_atomic(path, json.dumps(dict(list(stored.items())[-SEEN_MODELS:]), ensure_ascii=False))


def _seen_ones(engine_id):
    """{model: the middle of its last ordinary answers, in the shape of a measure}."""
    stored = storage.read_json(Path(_m.DATA) / SEEN, None)
    out = {}
    for key, one in (stored if isinstance(stored, dict) else {}).items():
        engine, _, model = str(key).partition("|")
        last = [v for v in one.get("last", []) if _positive(v)] if isinstance(one, dict) else []
        if engine == engine_id and model and last:
            out[model] = {
                "modele": model,
                "moteur": engine,
                "ok": True,
                "tok_s": round(statistics.median(last), 1),
                "date": one.get("date", ""),
                "machine": one.get("machine"),
                "prevu": one.get("prevu"),
                "ordinary": True,
            }
    return out


def _last_ones(engine_id):
    """{model: its last successful measure on this engine}; without one, its last ordinary answers."""
    return _seen_ones(engine_id) | {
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


def today():
    """{"card", "driver"} of the main graphics card now; {} while the machine is not known or has no card of its own."""
    from . import fit_assistant, model_fit

    profile = model_fit.ready_profile()
    facts = fit_assistant.machine(profile) if profile is not None else None
    cards = [card for card in (facts or {}).get("cards", []) if not card["integrated"]]
    best = max(cards, key=lambda card: card["vram_total"], default=None)
    return {"card": best["name"], "driver": best.get("driver", "")} if best else {}


def _machine_of(one):
    """The card and the driver kept with a measure; {} for one of before they were kept."""
    return one["machine"] if isinstance(one.get("machine"), dict) else {}


def _of_this_card(one, card):
    """False for a measure made with another card: it says nothing of this one."""
    then = _machine_of(one).get("card")
    return not (then and card and then != card)


def changes(one, now):
    """What changed since the measure `one`: [{"what": "card" | "driver" | "version", "before", "after"}]. What was not
    kept then, or is not known now, is not a change. `now`: `today()` with the "version" of the engine."""
    then = {**_machine_of(one), "version": one.get("version")}
    return [
        {"what": what, "before": str(then[what]), "after": str(now[what])}
        for what in ("card", "driver", "version")
        if then.get(what) and now.get(what) and str(then[what]) != str(now[what])
    ]


_CHANGED = {
    "card": "la carte graphique a changé ({} avant, {} maintenant)",
    "driver": "le pilote de la carte a changé ({} avant, {} maintenant)",
    "version": "le moteur a changé de version ({} avant, {} maintenant)",
}


def to_redo(engine, model):
    """One sentence when the last measure of this model no longer speaks of this machine, "" otherwise."""
    one = _last_ones(engine.id).get(model)
    if one is None:
        return ""
    found = changes(one, dict(today(), version=_version(engine)))
    said = [_t(_CHANGED[change["what"]]).format(change["before"], change["after"]) for change in found]
    return _t("Mesure à refaire : {}.").format(", ".join(said)) if said else ""


def _version(engine):
    try:
        return str(engine.status().get("version") or "")
    except Exception:  # noqa: BLE001  (an engine that does not answer has no version to compare)
        return ""


def slower(engine_id, model):
    """One sentence when an update made this model clearly slower here, "" otherwise.

    The last measure is compared with the one before it that had another version or another driver, on the same card and
    in the same mode: a bad build was seen five times slower than the one before it."""
    mine = [
        one
        for one in _measures()
        if (one.get("moteur"), one.get("modele")) == (engine_id, model)
        and one.get("ok")
        and _positive(one.get("tok_s"))
    ]
    if not mine:
        return ""
    last = mine[-1]
    now = {**_machine_of(last), "version": last.get("version")}
    for one in reversed(mine[:-1]):
        found = changes(one, now)
        if not found or one.get("mode") != last.get("mode"):
            continue
        if found[0]["what"] == "card" or last["tok_s"] >= CLEARLY * one["tok_s"]:
            return ""
        said = _t(_CHANGED[found[-1]["what"]]).format(found[-1]["before"], found[-1]["after"])
        return _t("Plus lent depuis la mise à jour : {} jetons/s avant, {} maintenant ; {}.").format(
            round(one["tok_s"], 1), round(last["tok_s"], 1), said
        ) + (
            " " + _t("Tu peux revenir à la version d'avant dans Modèles › Moteurs.")
            if found[-1]["what"] == "version"
            else ""
        )
    return ""


def correction(engine_id, card=""):
    """{"calibration", "calibration_spread"} for `placement.plan`: measured over predicted, 1 while nothing was measured.
    A measure made with another graphics `card` than the one of today does not count."""
    ratios = {True: [], False: []}
    for one in _last_ones(engine_id).values():
        predicted = one.get("prevu") if isinstance(one.get("prevu"), dict) else {}
        if _positive(predicted.get("tok_s")) and _of_this_card(one, card):
            ratios[bool(predicted.get("on_card"))].append(one["tok_s"] / predicted["tok_s"])
    card, spread = (
        min(MOST, max(LEAST, statistics.median(ratios[side]))) if ratios[side] else 1.0 for side in (True, False)
    )
    return {"calibration": card, "calibration_spread": spread}


def of_model(engine_id, model):
    """`{"speed", "first_token_s", "when", "reading"}` of the last successful measure of this model on this engine, or
    None. `reading`: `long_reading`."""
    one = _last_ones(engine_id).get(model)
    return one and {
        "speed": one["tok_s"],
        "first_token_s": one.get("premier_jeton_s"),
        "when": one.get("date", ""),
        "reading": long_reading(one),
        "least_free": tightest(one),
    }


def long_reading(one):
    """{"tokens", "seconds"}: the longest text this measure had read, and the wait before the first word; None when the
    measure did not read any (those of before, an engine that does not say)."""
    kept = [
        read
        for read in (one.get("lectures") if isinstance(one.get("lectures"), list) else [])
        if isinstance(read, dict) and _positive(read.get("jetons")) and _positive(read.get("tok_s"))
    ]
    if not kept:
        return None
    longest = max(kept, key=lambda read: read["jetons"])
    return {"tokens": longest["jetons"], "seconds": round(longest["jetons"] / longest["tok_s"], 1)}


def tightest(one):
    """{"ram", "vram"}: the least memory (bytes) that stayed free while this measure ran, None when it was not read."""
    seen = one.get("serre") if isinstance(one.get("serre"), dict) else {}
    ram, vram = seen.get("ram_libre"), seen.get("vram_libre")
    return {"ram": ram, "vram": vram} if ram is not None or vram is not None else None


def too_slow(engine_id):
    """The models measured here under `TOO_SLOW`: the router never picks one on its own."""
    return {model for model, one in _last_ones(engine_id).items() if one["tok_s"] < TOO_SLOW}


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _read, initial=True)
