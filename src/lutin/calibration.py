"""« Optimiser pour cette machine »: measure, on THIS machine, how many processor cores give the fastest generation,
then propose that setting.

Why measure: on a processor, the writing speed depends mostly on memory, not on the number of cores. Beyond a certain
number, extra cores get in each other's way (and in the way of the rest of the machine) without writing faster; the
right number depends on the processor (fast and efficient cores, hyperthreading), the memory and what runs alongside.
No rule is valid everywhere: we try and keep the best.

What is measured: the writing throughput (tokens/s) of the chosen model, with each number of cores, twice. What is
proposed: the SMALLEST number of cores whose throughput is within 3% of the best (at equal speed, cores are left to
the rest of the machine). Nothing is applied without the person's click.
"""

import json
import os
import statistics
import threading
import time

from . import bench
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t
from .ollama_client import Ollama
from . import app_context as _context

# A smaller number of cores is preferred if it writes within 3% of the best.
TOLERANCE = 0.03
REPEATS = 2
CALIBRATION = {
    "en_cours": False,
    "etape": "",
    "erreur": "",
    "annule": False,
    "resultats": [],
    "recommande": None,
    "modele": "",
    "date": "",
}


def candidates(limite=0, cpus=None):
    """The numbers of cores to try: a third, a half, two thirds and all of what the process can use (at least 2)."""
    base = int(limite or cpus or os.cpu_count() or 4)
    return sorted({max(2, min(base, round(base * f))) for f in (1 / 3, 1 / 2, 2 / 3, 1)})


def choose(resultats, tolerance=TOLERANCE):
    """The smallest number of cores whose throughput is within `tolerance` of the best. None if nothing was measured."""
    measures = [r for r in resultats if r.get("tok_s")]
    if not measures:
        return None
    best = max(r["tok_s"] for r in measures)
    return min(r["fils"] for r in measures if r["tok_s"] >= best * (1 - tolerance))


def path():
    """The file where the last calibration result is kept."""
    return _m.DATA / "calibrage.json"


def state():
    """What the page shows: the progress, or the last result kept on disk."""
    if not CALIBRATION["resultats"] and not CALIBRATION["en_cours"] and not CALIBRATION["erreur"]:
        kept = _m.read_json(path(), {})
        if isinstance(kept, dict) and kept.get("resultats"):
            return dict(kept, en_cours=False, etape="", erreur="")
    return {k: CALIBRATION[k] for k in ("en_cours", "etape", "erreur", "resultats", "recommande", "modele", "date")}


def unavailable():
    """Why the calibration cannot run here, or "" when it can. It measures Ollama, the only engine that takes the number of
    cores with each request (`num_thread`): another engine of this machine is told, not measured with Ollama's model."""
    engine = _m.local_engine()
    if engine.id != "ollama":
        return _t("Le calibrage des cœurs ne mesure qu'Ollama ; le moteur de cette machine est « {} ».").format(
            engine.name
        )
    return ""


def measure_threads(ollama, model, fils, num_ctx, repetitions=REPEATS):
    """Average writing throughput (tokens/s) of the model with `fils` cores, or None if Ollama could measure nothing."""
    bench_run = bench.Bench(ollama, model, num_ctx, 300, options={"num_thread": fils})
    values = []
    for _ in range(repetitions):
        speed = bench_run.vitesse().get("tok_s")
        if speed:
            values.append(speed)
    return round(statistics.mean(values), 1) if values else None


def start(mesure=None):
    """Start the calibration in the background on the model chosen in Settings.

    One at a time, and not during an answer or a benchmark (the measures would be skewed).
    """
    mesure = mesure or measure_threads
    reason = unavailable()
    if reason:
        raise ValueError(reason)
    current_settings = _m.settings()
    model = current_settings["modele"]
    with _m.TURNS_LOCK:
        if _m.ACTIVE_TURNS:
            raise ValueError(_t("Une réponse est en cours : la mesure serait faussée. Attends sa fin."))
        if _m.BENCH["en_cours"] or CALIBRATION["en_cours"]:
            raise ValueError(_t("Une mesure est déjà en cours."))
        if model not in _m.ollama_state()["installes"]:
            raise ValueError(
                _t(
                    "Le modèle « {} » n'est pas installé : installe-le ou choisis-en un autre dans le menu des modèles, sous le champ du message."
                ).format(model)
            )
        from .hardware import cpus_available

        counts = candidates(cpus_available())
        if len(counts) < 2:
            raise ValueError(_t("Cette machine n'a que {} cœurs : il n'y a rien à comparer.").format(cpus_available()))
        CALIBRATION.update(
            en_cours=True,
            etape=_t("démarrage"),
            erreur="",
            annule=False,
            resultats=[],
            recommande=None,
            modele=model,
            date="",
        )
        _m.BENCH.update(en_cours="calibrage", etape=_t("calibrage"))  # blocks the benchmarks meanwhile

    def work():
        ollama = Ollama(_m.OLLAMA)
        try:
            for i, threads in enumerate(counts):
                if CALIBRATION["annule"]:
                    break
                CALIBRATION["etape"] = _t("{} cœurs ({}/{})").format(threads, i + 1, len(counts))
                try:
                    tok_s = mesure(ollama, model, threads, current_settings["num_ctx"])
                except Exception as error:  # noqa: BLE001  (an Ollama failure stops the measure, never the application)
                    CALIBRATION["erreur"] = str(error)[:200]
                    break
                CALIBRATION["resultats"].append({"fils": threads, "tok_s": tok_s})
            CALIBRATION["recommande"] = choose(CALIBRATION["resultats"])
            CALIBRATION["date"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            if CALIBRATION["resultats"] and not CALIBRATION["annule"]:
                try:
                    path().write_text(
                        json.dumps(
                            {k: CALIBRATION[k] for k in ("resultats", "recommande", "modele", "date")},
                            ensure_ascii=False,
                        ),
                        encoding="utf-8",
                    )
                except OSError:
                    pass
        finally:
            CALIBRATION.update(en_cours=False, etape="")
            _m.BENCH.update(en_cours="", etape="")

    threading.Thread(target=work, daemon=True, name="calibrage").start()
    return {"ok": True, "essais": counts}


def cancel():
    """Ask the running calibration to stop after the current measure."""
    CALIBRATION["annule"] = True
    return {"ok": True}


def apply():
    """Save the recommended number of cores in the settings."""
    current = state()
    if not current.get("recommande"):
        raise ValueError(_t("Aucun résultat à appliquer : lance d'abord la mesure."))
    _m.save_settings({"num_thread": int(current["recommande"])})
    return {"ok": True, "num_thread": int(current["recommande"])}


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CALIBRATION, initial=True)
