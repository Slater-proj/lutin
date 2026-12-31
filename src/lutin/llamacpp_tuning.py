"""« Trouver le meilleur réglage » for a mixture-of-experts model on llama.cpp (2.1): measure, on THIS machine, where the
experts should live, then propose that setting.

A mixture-of-experts model (Qwen3 30B-A3B, gpt-oss...) only uses a few of its experts for each word: they can stay in the
computer's memory while the rest of the model goes on the graphics card (`--n-cpu-moe N`: the experts of the first N
layers on the processor). The right N depends on the card, the memory and the model: too small and the model does not
fit on the card (it does not start, or crawls), too large and the card waits for the processor. Lutin's default lets
llama.cpp place the model itself (`--fit`). No rule is valid everywhere: we try and keep the fastest.

What is tried, with the server Lutin would really start (same program, variant, cache and window): the default (0),
the person's current setting, then the experts of all the layers on the processor, of three quarters, half and a
quarter of them. Going down stops at the first setting that does not start or is slower than the one before (more of
the model on the card only helps while it fits). Each setting writes the same short answer twice; its speed is the
median. What is proposed: the fastest, when it is at least MIN_GAIN faster than the current setting. Nothing is applied
without the person's click (it is the setting « experts on the processor » of llama.cpp).

During the search (a few minutes, and it can be stopped) an answer does not wait: it is refused at once with a
message that says why. The managed server is stopped at the end, and the next
message starts it again with the setting chosen. Only for a managed llama.cpp, without the router mode.
"""

import statistics
import threading
import time
from pathlib import Path

from . import gguf_parts, gguf_header
from .i18n import t as _t
from . import app_context as _context

PROMPT = "Write a short Python function that adds two numbers, with a one-line docstring."
TOKENS = 96
REPEATS = 2
WINDOW = 4096
MIN_GAIN = 1.05  # proposed only when at least 5 % faster than the current setting
SLOWER = 0.98  # going down stops at a setting slower than the one before
STATE = {}
_lock = threading.Lock()


class TuningError(Exception):
    """The search cannot run here: the message says why, in plain words."""


def _blank():
    return {
        "etat": "",
        "genre": "experts",  # "options": the search of `llamacpp_sweep`, which shares this state
        "modele": "",
        "couches": 0,
        "actuel": 0,
        "essais": [],
        "meilleur": None,
        "conseil": "",
        "erreur": "",
        "debut": 0.0,
        "fin": 0.0,
        "arret": False,
        "interrompue": False,
    }


STATE.update(_blank())


def plan(layers, current):
    """The settings tried, in order: the default (0), the current one, then fewer and fewer layers' experts on the
    processor."""
    tried = [0]
    if current and current not in tried:
        tried.append(int(current))
    for quarters in (4, 3, 2, 1):
        count = max(1, round(layers * quarters / 4))
        if count not in tried:
            tried.append(count)
    return tried


def check(engine, model):
    """(layers, current setting) when the search can run for `model`, else TuningError with the reason."""
    from .llamacpp_engine import command_line

    if engine.is_external():
        raise TuningError(_t("Ce llama.cpp est un serveur externe : Lutin ne choisit pas ses réglages."))
    if engine.router_active():
        raise TuningError(
            _t(
                "La recherche ne marche pas en mode routeur : désactive-le le temps de la recherche (Modèles › Moteurs)."
            )
        )
    exe = engine.server_ready()
    if exe is None:
        raise TuningError(_t("llama.cpp n'est pas installé : Modèles › Moteurs › Installer."))
    if "--n-cpu-moe" not in command_line.server_help(exe):
        raise TuningError(
            _t("Cette version de llama-server ne sait pas garder les experts sur le processeur : mets-la à jour.")
        )
    path = engine._model_file(model)
    if not gguf_parts.is_model_file(path.name):
        raise TuningError(_t("« {} » n'est pas un modèle que llama-server peut lancer.").format(model))
    header = gguf_header.layers_and_experts(path)
    if not _has_experts(header):
        raise TuningError(
            _t(
                "« {} » n'est pas un modèle à experts : llama.cpp le place déjà au mieux sur la carte graphique, il n'y a rien à chercher."
            ).format(model)
        )
    return int(header["layers"]), int(engine.config().get("n_cpu_moe") or 0)


def _has_experts(header):
    return int(header.get("experts") or 0) > 1 and bool(header.get("layers"))


def candidates(engine):
    """[(name, has experts)] for the installed models, in the order of the list: only the ones with experts can be
    searched (`check`). Only their headers are read, nothing starts. [] for an external server."""
    from .llamacpp_engine import EngineError

    if engine.is_external():
        return []
    found = []
    for name in engine.models().get("installes", []):
        try:
            path = Path(engine._model_file(name))
        except EngineError:  # gone since the list, or a part of a model
            continue
        if gguf_parts.is_model_file(path.name):
            found.append((name, _has_experts(gguf_header.layers_and_experts(path))))
    return found


def start(engine, model, busy):
    """Start the search in the background. `busy()` is true while an answer or a measure runs.

    The engine is claimed here, before the thread runs (`essai_moe`, under the server's lock, only when no answer uses
    it): from then on an answer is refused with a message, and none can start a server the first trial would kill."""
    layers, current = check(engine, model)
    claim(model, current, busy, couches=layers)
    launch(_run, engine, model, plan(layers, current), current)


def claim(model, current, busy, **more):
    """The engine belongs to a search from here on, or `TuningError` says why it cannot."""
    from .llamacpp_engine import llamacpp

    with _lock:
        if STATE["etat"] == "en cours":
            raise TuningError(_t("Une recherche est déjà en cours."))
        if busy():
            raise TuningError(_t("Une réponse ou une mesure est en cours : attends sa fin."))
        with llamacpp.SERVER["verrou"]:
            if llamacpp.SERVER["actifs"]:
                raise TuningError(_t("Une réponse ou une mesure est en cours : attends sa fin."))
            llamacpp.SERVER["essai_moe"] = current
        STATE.update(_blank(), etat="en cours", modele=model, actuel=current, debut=time.time(), **more)


def launch(work, *given):
    """Runs a search that has claimed the engine; the claim is given back when its thread cannot start."""
    from .llamacpp_engine import llamacpp

    try:
        threading.Thread(target=work, args=given, daemon=True).start()
    except Exception:
        # never started: nothing is claimed, the next search may run
        with _lock:
            STATE.update(_blank())
        llamacpp.SERVER["essai_moe"] = None
        raise


def running():
    with _lock:
        return STATE["etat"] == "en cours"


def stop():
    """Ask the search to stop after the setting being measured."""
    with _lock:
        if STATE["etat"] == "en cours":
            STATE["arret"] = True


def interrupted():
    """Something else stopped or changed the server during the search (an unload, an update, a setting): the figures are
    not trusted, the search stops and proposes nothing."""
    with _lock:
        if STATE["etat"] == "en cours":
            STATE["arret"] = True
            STATE["interrompue"] = True


def _speed(engine, model, count):
    """Median writing speed (tokens/s) of the server started with `count` layers' experts on the processor."""
    from .llamacpp_engine import llamacpp
    from .openai_engine import OpenAIEngine

    llamacpp.SERVER["essai_moe"] = count
    engine.stop()
    engine.start(model, WINDOW)
    body = {
        "model": model,
        "messages": [{"role": "user", "content": PROMPT}],
        "options": {"num_ctx": WINDOW, "num_predict": TOKENS, "temperature": 0, "seed": 1},
    }
    speeds = []
    for _ in range(REPEATS):
        # not through the gate: the server Lutin has just started here, and `LlamaCppEngine.chat` refuses while a search runs
        answer = OpenAIEngine.chat(engine, body, 300)
        written, seconds = int(answer.get("eval_count") or 0), (answer.get("eval_duration") or 0) / 1e9
        if written and seconds > 0:
            speeds.append(written / seconds)
    if not speeds:
        raise TuningError(_t("Le serveur n'a pas donné sa vitesse."))
    return round(statistics.median(speeds), 1)


def _run(engine, model, settings, current):
    from .llamacpp_engine import llamacpp

    trials = []
    llamacpp.SERVER["essai_fil"] = threading.get_ident()  # its own stops of the server are not an interruption
    try:
        best, advice, state = _search(engine, model, settings, current, trials, llamacpp)
    except Exception as error:  # noqa: BLE001  (whatever happens, the search ends: it never stays « en cours »)
        best, advice, state = (
            None,
            _t("La recherche s'est arrêtée sur une erreur : {}").format(str(error)[:200]),
            "arrete",
        )
    with _lock:
        STATE.update(
            etat=state,
            modele=model,
            actuel=current,
            essais=trials,
            meilleur=best,
            conseil=advice,
            fin=time.time(),
        )


def _search(engine, model, settings, current, trials, llamacpp):
    """The trials, one setting after the other (`trials` grows as they are measured), then (best, advice, state)."""
    try:
        for count in settings:
            if STATE["arret"]:
                break
            trial = {"n_cpu_moe": count, "vitesse": None, "erreur": ""}
            try:
                trial["vitesse"] = _speed(engine, model, count)
            except Exception as error:  # noqa: BLE001  (a setting that does not start is a result, not a failure)
                trial["erreur"] = str(error)[:300]
            trials.append(trial)
            with _lock:
                STATE["essais"] = [dict(t) for t in trials]
            # Going down (fewer layers' experts on the processor): stop once it no longer starts or gets slower.
            larger = [t for t in trials[:-1] if t["n_cpu_moe"] > count > 0]
            if larger and (
                trial["vitesse"] is None
                or (larger[-1]["vitesse"] and trial["vitesse"] < larger[-1]["vitesse"] * SLOWER)
            ):
                break
    finally:
        llamacpp.SERVER["essai_moe"] = None
        llamacpp.SERVER["essai_fil"] = None
        engine.stop()
    with _lock:
        stopped, cut = STATE["arret"], STATE["interrompue"]
    best, advice = _summary(trials, current, stopped, cut)
    return best, advice, "arrete" if stopped else "fini"


def _summary(trials, current, stopped, cut):
    """(the setting to propose or None, the advice in words)."""
    if cut:
        return None, _t(
            "Recherche interrompue : le moteur a été arrêté ou réglé pendant un essai, les mesures ne sont pas sûres. Relance-la quand rien d'autre ne tourne."
        )
    if stopped:
        return None, _t(
            "Recherche arrêtée avant la fin : rien n'est proposé. Relance-la pour comparer tous les réglages."
        )
    measured = [t for t in trials if t["vitesse"]]
    best = max(measured, key=lambda t: t["vitesse"], default=None)
    now = next((t for t in measured if t["n_cpu_moe"] == current), None)
    if best is None:
        advice = _t("Aucun réglage n'a démarré : le modèle ne tient peut-être pas dans la mémoire de cette machine.")
    elif best["n_cpu_moe"] == current or (now and best["vitesse"] < now["vitesse"] * MIN_GAIN):
        advice = _t("Ton réglage actuel est déjà le meilleur mesuré : rien à changer.")
        best = None
    elif best["n_cpu_moe"] == 0:
        advice = _t(
            "Le placement automatique de llama.cpp est le plus rapide ({} jetons/s) : remets le réglage à 0."
        ).format(best["vitesse"])
    else:
        advice = _t(
            "Le plus rapide : les experts de {} couches sur le processeur ({} jetons/s). Applique ce réglage pour le garder."
        ).format(best["n_cpu_moe"], best["vitesse"])
    return (best["n_cpu_moe"] if best else None), advice


def view():
    """The state of the search, as the page shows it."""
    with _lock:
        return {key: (list(value) if isinstance(value, list) else value) for key, value in STATE.items()}


_context.register(__name__, STATE, initial=True)
