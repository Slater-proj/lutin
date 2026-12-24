"""« Optimiser (5 min) »: measure, for one model on llama.cpp, the options that no rule can choose (3.0, E.4 and E.5).

Where the layers and the experts go is planned (`placement`) or searched (`llamacpp_tuning`). Two more options change the
speed, by how much depends on the card, the memory and the model, and the wrong value slows everything down:

- **the size of what is read at once** (`--ubatch-size`, 512 by default). Larger, a long text is often read much faster, and
  more of the card is taken: a model that filled it then overflows;
- **the words the model guesses ahead** (`--spec-type draft-mtp`), only for a model whose file holds the layers trained for
  it (`nextn_predict_layers`). The text stays the same; whether it is faster is not certain.

The server Lutin would really start is started with one change at a time, over the best found so far. A change is kept when
it gains at least 5 % on what it is for and loses less than 2 % elsewhere. No new trial begins past five minutes. Nothing is
applied without the person's click; what is applied belongs to that model alone, and is left out by itself when the server
refuses it. The search shares the state, the claim on the engine and the refusals of `llamacpp_tuning`: one at a time."""

import statistics
import threading
import time

from . import gguf_header, gguf_parts, memory_peak
from . import llamacpp_tuning as tuning
from .i18n import t as _t

BUDGET_S = 300
WINDOW = 8192
READ_WORDS = 2300  # about as many tokens, never read before
GAIN, LOSS = 1.05, 0.98
BATCHES = (1024, 2048)
SETTING = "mesures"  # config section of llama.cpp: {model: {"ubatch", "mtp", "lecture", "ecriture", ...}}


def clean(entry):
    """The measured options of a model as they are kept: only known ones, with a value llama-server takes."""
    entry = entry if isinstance(entry, dict) else {}
    kept = {}
    if entry.get("ubatch") in BATCHES:
        kept["ubatch"] = entry["ubatch"]
    if entry.get("mtp") is True:
        kept["mtp"] = True
    return kept


def check(engine, model):
    """The changes worth trying for `model`, else `TuningError` with the reason."""
    from .llamacpp_engine import command_line

    if engine.is_external():
        raise tuning.TuningError(_t("Ce llama.cpp est un serveur externe : Lutin ne choisit pas ses réglages."))
    if engine.router_active():
        raise tuning.TuningError(
            _t(
                "La recherche ne marche pas en mode routeur : désactive-le le temps de la recherche (Modèles › Moteurs)."
            )
        )
    exe = engine.server_ready()
    if exe is None:
        raise tuning.TuningError(_t("llama.cpp n'est pas installé : Modèles › Moteurs › Installer."))
    path = engine._model_file(model)
    if not gguf_parts.is_model_file(path.name):
        raise tuning.TuningError(_t("« {} » n'est pas un modèle que llama-server peut lancer.").format(model))
    help_text = command_line.server_help(exe)
    changes = [{"ubatch": size} for size in BATCHES] if "--ubatch-size" in help_text else []
    if command_line.lists_type(help_text, command_line.MTP_TYPE) and gguf_header.guesses_ahead(path):
        changes.append({"mtp": True})
    if not changes:
        raise tuning.TuningError(_t("Cette version de llama-server n'a rien à régler pour ce modèle : mets-la à jour."))
    return changes


def start(engine, model, busy):
    """Start the search in the background; the engine is claimed first, as `llamacpp_tuning.start` does."""
    changes = check(engine, model)
    current = int(engine.config().get("n_cpu_moe") or 0)
    tuning.claim(model, current, busy, genre="options")
    tuning.launch(_run, engine, model, changes)


def _figures(engine, model, options):
    """{"ecriture", "lecture", "ram_libre", "vram_libre"} of the server started with these options."""
    from .engine_bench import random_words
    from .llamacpp_engine import llamacpp
    from .openai_engine import OpenAIEngine

    llamacpp.SERVER["essai_options"] = dict(options)
    _allow(model)  # refused once, for want of memory perhaps: asked again
    engine.stop()

    def ask(text, tokens):
        body = {
            "model": model,
            "messages": [{"role": "user", "content": text}],
            "options": {"num_ctx": WINDOW, "num_predict": tokens, "temperature": 0, "seed": 1},
        }
        # not through the gate: the server Lutin has just started here, and `LlamaCppEngine.chat` refuses during a search
        return OpenAIEngine.chat(engine, body, 300)

    with memory_peak.Watch() as seen:
        engine.start(model, WINDOW)
        refused = model in llamacpp.SERVER["mesures_refuse"]
        written = []
        for _ in range(tuning.REPEATS):
            answer = ask(tuning.PROMPT, tuning.TOKENS)
            count, seconds = int(answer.get("eval_count") or 0), (answer.get("eval_duration") or 0) / 1e9
            if count and seconds > 0:
                written.append(count / seconds)
        answer = ask(random_words(READ_WORDS), 4)
        count, seconds = int(answer.get("prompt_eval_count") or 0), (answer.get("prompt_eval_duration") or 0) / 1e9
    if refused and options:
        _allow(model)
        raise tuning.TuningError(_t("Ce serveur refuse ce réglage."))
    if not written:
        raise tuning.TuningError(_t("Le serveur n'a pas donné sa vitesse."))
    read = round(count / seconds) if count >= READ_WORDS / 2 and seconds > 0 else None
    return {"ecriture": round(statistics.median(written), 1), "lecture": read, **seen.result()}


def _allow(model):
    from .llamacpp_engine import llamacpp

    llamacpp.SERVER["mesures_refuse"] = llamacpp.SERVER["mesures_refuse"] - {model}


def in_use(engine, model):
    """Does the server take the options kept for this model? Not in router mode, nor once it refused to start with them."""
    from .llamacpp_engine import llamacpp

    return not engine.router_active() and model not in llamacpp.SERVER["mesures_refuse"]


def better(change, now, before):
    """Does this change pay? What it is for must gain, the rest must not lose."""
    write = now["ecriture"] / before["ecriture"]
    read = now["lecture"] / before["lecture"] if now["lecture"] and before["lecture"] else None
    if "mtp" in change:
        return write >= GAIN and (read is None or read >= LOSS)
    return read is not None and read >= GAIN and write >= LOSS


def _run(engine, model, changes):
    from .llamacpp_engine import llamacpp

    trials, best, kept, applied = [], None, {}, options_kept(engine)
    llamacpp.SERVER["essai_fil"] = threading.get_ident()
    began, longest = time.monotonic(), 0.0
    try:
        for change in [{}, *changes]:
            if tuning.STATE["arret"] or (best and time.monotonic() - began + longest >= BUDGET_S):
                break
            tried, options = time.monotonic(), {**kept, **change}
            trial = {"options": options, "ecriture": None, "lecture": None, "erreur": "", "garde": False}
            try:
                trial.update(_figures(engine, model, options))
            except Exception as error:  # noqa: BLE001 — options the server refuses are a result, not a failure
                trial["erreur"] = str(error)[:300]
            longest = max(longest, time.monotonic() - tried)
            trials.append(trial)
            if not trial["erreur"] and (best is None or better(change, trial, best)):
                best, kept, trial["garde"] = trial, options, True
            with tuning._lock:
                tuning.STATE["essais"] = [dict(t) for t in trials]
            if best is None:
                break  # it does not start as it is: no change of these would help
            if trial["erreur"] and "ubatch" in change:
                continue
    finally:
        llamacpp.SERVER.update(essai_moe=None, essai_options=None, essai_fil=None)
        engine.stop()
    with tuning._lock:
        stopped, cut = tuning.STATE["arret"], tuning.STATE["interrompue"]
        tuning.STATE.update(
            etat="arrete" if stopped else "fini",
            meilleur=None if stopped or not kept else {"options": kept, "avant": trials[0], "apres": best},
            conseil=_advice(trials, kept, best, stopped, cut, model in applied),
            fin=time.time(),
        )


def _advice(trials, kept, best, stopped, cut, applied=False):
    if cut or stopped:
        return tuning._summary([], 0, stopped, cut)[1]
    if best is None:
        return _t("Le modèle n'a pas démarré : {}").format(trials[0]["erreur"][:200] if trials else "")
    if not kept and applied:
        return _t(
            "Les réglages de Lutin sont maintenant les meilleurs mesurés : reviens à eux, le réglage en service ne vaut plus la peine."
        )
    if not kept:
        return _t("Les réglages de Lutin sont déjà les meilleurs mesurés pour ce modèle : rien à changer.")
    before, said = trials[0], []
    if best["lecture"] and before["lecture"] and best["lecture"] >= before["lecture"] * GAIN:
        said.append(_t("un long texte est lu {} fois plus vite").format(_times(best["lecture"] / before["lecture"])))
    if best["ecriture"] >= before["ecriture"] * GAIN:
        said.append(_t("il écrit {} fois plus vite").format(_times(best["ecriture"] / before["ecriture"])))
    return _t("Mieux avec un autre réglage : {}.").format(", ".join(said))


def _times(ratio):
    from .i18n import language

    text = f"{ratio:.1f}"
    return text if language() == "en" else text.replace(".", ",")


def options_kept(engine):
    """{model: entry} of the options the person applied."""
    entries = engine.config().get(SETTING)
    return {name: entry for name, entry in entries.items() if clean(entry)} if isinstance(entries, dict) else {}


def apply(engine):
    """Keep what the last search proposes, for its model; the server takes it at its next start."""
    from .llamacpp_engine import configure

    with tuning._lock:
        state = dict(tuning.STATE)
    if state["genre"] != "options" or not isinstance(state["meilleur"], dict):
        raise tuning.TuningError(_t("Il n'y a rien à appliquer : lance d'abord la recherche."))
    found = state["meilleur"]
    entry = {
        **clean(found["options"]),
        "avant": {k: found["avant"][k] for k in ("ecriture", "lecture")},
        "apres": {k: found["apres"][k] for k in ("ecriture", "lecture")},
        "date": time.strftime("%Y-%m-%d"),
        "version": str(engine.status().get("version") or ""),
    }
    configure("llamacpp", **{SETTING: {**options_kept(engine), state["modele"]: entry}})
    _allow(state["modele"])
    engine.stop()


def forget(engine, model):
    """Back to Lutin's own settings for this model."""
    from .llamacpp_engine import configure

    entries = options_kept(engine)
    if entries.pop(model, None) is not None:
        configure("llamacpp", **{SETTING: entries})
        engine.stop()
