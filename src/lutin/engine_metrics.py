"""What each engine REALLY delivers on this machine: one measurement per engine and per model, kept and ranked.

Writing speed, delay before the first word, loading time.

The existing bench (bench_moteurs) compares Ollama and llama.cpp with the same model. Here ANY active engine (Ollama,
llama.cpp, Colibri, LM Studio, any OpenAI-compatible server) is measured with ITS model, because model names differ
from one engine to another. The ranking advises nothing but what was measured here: no guessed rule. A measurement
loads the model and writes a short answer (a few seconds to a few minutes depending on the model); it writes nothing
into the conversations.
"""

import json
import threading
import time
from pathlib import Path

from . import engine_bench, engines, memory_peak
from .config import replace_retrying
from .i18n import t as _t
from . import app_context as _context

FILE = "mesures_moteurs.json"
MAX = 200
STATE = {"en_cours": False, "moteur": "", "modele": "", "erreur": "", "debut": 0.0}
LOCK = threading.Lock()


def display_name(moteur):
    """The name the user recognises: for another OpenAI-compatible server, its address.

    ExLlamaV3, LM Studio and Colibri have their own name (ADR 0020).
    """
    if getattr(moteur, "id", "") == "openai":
        address = str(moteur.address() if hasattr(moteur, "address") else "")
        return _t("Serveur compatible OpenAI") + (" (" + address + ")" if address else "")
    return str(getattr(moteur, "name", getattr(moteur, "id", "?")))


def load(dossier):
    """The kept measurements of the data folder, oldest first; empty when the file is missing or unreadable."""
    try:
        data = json.loads((Path(dossier) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def _write(folder, measurements):
    path = Path(folder) / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(measurements[-MAX:], ensure_ascii=False, indent=1), encoding="utf-8")
    replace_retrying(tmp, path)


def record(dossier, moteur, model, mesure, mode="rapide", date=None):
    """Keep a measurement (successful or not: a measured failure is information). Returns the entry kept."""
    entry = {
        "date": date or time.strftime("%Y-%m-%d %H:%M"),
        "moteur": moteur.id,
        "nom": display_name(moteur),
        "modele": model,
        "mode": mode,
        "ok": bool(mesure.get("ok")),
        "tok_s": mesure.get("tok_s"),
        "premier_jeton_s": mesure.get("premier_jeton_s"),
        "charge_s": mesure.get("charge_s"),
        "lecture_tok_s": mesure.get("lecture_tok_s"),
        "lectures": mesure.get("lectures") or [],  # how fast a long text is read (`engine_bench.reading`)
        "ram": mesure.get("ram"),
        "vram": mesure.get("vram"),
        "serre": mesure.get("serre"),  # the least memory that stayed free while it ran (`memory_peak`)
        "version": mesure.get("version", ""),
        "machine": mesure.get("machine"),  # the card and its driver that day (`measured_speed.today`)
        "prevu": mesure.get("prevu"),  # what the planner said before the measure (`measured_speed`)
        "erreur": ("; ".join(mesure.get("erreurs") or []))[:200],
    }
    with LOCK:
        measurements = [*load(dossier), entry]
        _write(dossier, measurements)
    return entry


def ranking(mesures):
    """The last SUCCESSFUL measurement of each (displayed engine, model) pair, fastest first.

    Each item is {..., rang, le_plus_rapide}.
    """
    last = {}
    for measurement in mesures:
        if measurement.get("ok") and measurement.get("tok_s"):
            last[(measurement.get("nom"), measurement.get("modele"))] = measurement
    ranked = sorted(last.values(), key=lambda item: -float(item["tok_s"]))
    for position, measurement in enumerate(ranked, 1):
        measurement["rang"] = position
    return ranked


def candidates(moteurs_, settings):
    """The engines on which a measurement is possible now, with the model that would be used.

    Returns [{moteur, nom, modele}]. A stopped engine is not started in the user's place, unless the first request does it.
    """
    result = []
    for engine in moteurs_.values():
        try:
            if not engines.ready(engine.status()):
                continue
            installed = list(engine.models().get("installes") or [])
        except Exception:  # noqa: BLE001  (an engine that does not answer is simply not offered)
            continue
        if not installed:
            continue
        wanted = str(settings.get("modele") or "")
        result.append(
            {
                "moteur": engine.id,
                "nom": display_name(engine),
                "modele": wanted if wanted in installed else installed[0],
                "modeles": installed[:60],
            }
        )
    return result


def view(dossier, moteurs_, settings):
    """What the page shows: the running state, the ranking, the engines offered and the number of measurements."""
    return {
        "etat": dict(STATE),
        "classement": ranking(load(dossier)),
        "candidats": candidates(moteurs_, settings) if not STATE["en_cours"] else [],
        "nombre": len(load(dossier)),
    }


def _said(source, *given):
    try:
        return source(*given) if source else None
    except Exception:  # noqa: BLE001  (a measure is worth keeping without what is said beside it)
        return None


def launch(
    dossier,
    moteur,
    model,
    mode="rapide",
    ctx=4096,
    memoire=None,
    synchrone=False,
    clock=time.monotonic,
    prevision=None,
    machine=None,
):
    """Measure `moteur` with `modele` in a thread.

    `prevision(ctx)` says what the planner predicts for this model: kept beside the measure, it tells how far off it is.
    `machine()` says the card and its driver: a later change of either calls for another measure.
    Raises ValueError if a measurement is already running, if the engine is stopped or if the model is not installed
    on it.
    """
    if mode not in engine_bench.PASSES:
        mode = "rapide"
    if not engines.ready(moteur.status()):
        raise ValueError(_t("Ce moteur ne répond pas : démarre-le d'abord (Modèles › Moteurs)."))
    if model not in (moteur.models().get("installes") or []):
        raise ValueError(_t("Ce modèle n'est pas installé sur ce moteur : {}").format(str(model)[:60]))
    with LOCK:
        if STATE["en_cours"]:
            raise ValueError(_t("Une mesure est déjà en cours : attends sa fin."))
        STATE.update(en_cours=True, moteur=display_name(moteur), modele=model, erreur="", debut=time.time())

    def work():
        try:
            with memory_peak.Watch() as seen:
                measurement = engine_bench.measure(moteur, model, mode, ctx, clock, memoire)
                if measurement.get("ok"):
                    measurement["lectures"] = _said(engine_bench.reading, moteur, model, ctx, clock)
            measurement["serre"] = seen.result()
            measurement["prevu"] = _said(prevision, ctx)
            measurement["machine"] = _said(machine)
            record(dossier, moteur, model, measurement, mode)
            STATE["erreur"] = (
                ""
                if measurement.get("ok")
                else ("; ".join(measurement.get("erreurs") or []) or _t("La mesure n'a pas abouti."))[:200]
            )
        except Exception as error:  # noqa: BLE001  (never a trace in the page)
            STATE["erreur"] = str(error)[:200]
        finally:
            STATE["en_cours"] = False

    if synchrone:
        work()
    else:
        threading.Thread(target=work, daemon=True, name="mesure-moteur").start()
    return dict(STATE)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, STATE, initial=True)
