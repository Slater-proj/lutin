"""« Optimiser (5 min) »: measure, for one model on llama.cpp, the options that no rule can choose (3.0, E.4 and E.5).

Where the layers and the experts go is planned (`placement`) or searched (`llamacpp_tuning`). Two more options change the
speed, by how much depends on the card, the memory and the model, and the wrong value slows everything down:

- **the size of what is read at once** (`--ubatch-size`, 512 by default). Larger, a long text is often read much faster, and
  more of the card is taken: a model that filled it then overflows;
- **the words the model guesses ahead** (`--spec-type draft-mtp`), only for a model whose file holds the layers trained for
  it (`nextn_predict_layers`). The text stays the same; whether it is faster is not certain;
- **the experts the processor computes itself** (`--moe-cache-cpu-share`), for a mixture of experts too big for the card:
  those the card does not hold are sent to it, or computed where they are. Which is faster depends on the memory and on the
  link to the card, and llama.cpp does not choose it.

Another belongs to the person: **a smaller model that guesses the next words** (`--spec-draft-model`), chosen among the
installed ones that cut a text into the same words. It can be kept as it is, or measured first (`start` with `draft`): it
then stays only if the answers come faster.

The server Lutin would really start is started with one change at a time, over the best found so far. A change is kept when
it gains at least 5 % on what it is for and loses less than 2 % elsewhere. No new trial begins past five minutes. Nothing is
applied without the person's click; what is applied belongs to that model alone, and is left out by itself when the server
refuses it. The search shares the state, the claim on the engine and the refusals of `llamacpp_tuning`: one at a time."""

import re
import statistics
import threading
import time

from . import app_context as _context
from . import gguf_header, gguf_parts, memory_peak
from . import llamacpp_tuning as tuning
from .i18n import t as _t

BUDGET_S = 300
WINDOW = 8192
READ_WORDS = 2300  # about as many tokens, never read before
GAIN, LOSS = 1.05, 0.98
# The small model reads the text too: a little slower to read is the price of a faster answer.
DRAFT_LOSS = 0.85
# A draft model is worth it when it is much lighter than the one it helps.
DRAFT_SHARE = 0.5
DRAFT_WORDS = 16  # the most words guessed at once that may be asked
_NAME = re.compile(r"^[^\r\n]{1,200}$")
BATCHES = (1024, 2048)
SHARES = (
    0.5,
    0.95,
)  # of the experts the card does not hold, how many the processor computes: those llama.cpp's own script tries
SETTING = "mesures"  # config section of llama.cpp: {model: {"ubatch", "mtp", "brouillon", "brouillon_max", ...}}


def clean(entry):
    """The measured options of a model as they are kept: only known ones, with a value llama-server takes."""
    entry = entry if isinstance(entry, dict) else {}
    kept = {}
    if entry.get("ubatch") in BATCHES:
        kept["ubatch"] = entry["ubatch"]
    if entry.get("partage") in SHARES:
        kept["partage"] = entry["partage"]
    if entry.get("mtp") is True:
        kept["mtp"] = True
    draft, most = entry.get("brouillon"), entry.get("brouillon_max")
    if isinstance(draft, str) and _NAME.match(draft):
        kept["brouillon"] = draft
        kept.pop("mtp", None)  # one way to guess at a time
        if isinstance(most, int) and not isinstance(most, bool) and 1 <= most <= DRAFT_WORDS:
            kept["brouillon_max"] = most
    return kept


def no_draft(engine, model):
    """Why this model cannot take a draft model here, "" when it can."""
    from .llamacpp_engine import command_line

    if engine.is_external():
        return _t("Ce llama.cpp est un serveur externe : Lutin ne choisit pas ses réglages.")
    exe = engine.server_ready()
    if exe is None:
        return _t("llama.cpp n'est pas installé : Modèles › Moteurs › Installer.")
    if engine.router_active():
        return _t("Le mode routeur est activé : un modèle d'appui n'y sert pas. Désactive-le dans Modèles › Moteurs.")
    if command_line.draft_names(command_line.server_help(exe)) is None:
        return _t("Cette version de llama.cpp ne prend pas de modèle d'appui : mets-la à jour (Modèles › Moteurs).")
    if engine._projector(model, engine._model_file(model)):
        return _t("Ce modèle voit les images : llama.cpp ne lui donne pas de modèle d'appui.")
    return ""


def suits(engine, model, draft):
    """Is `draft` much lighter than `model`, and does it cut a text into the same words?"""
    from .llamacpp_engine import command_line

    if draft == model or command_line.is_embedding(draft):
        return False
    sizes = engine.models()["tailles"]
    if not sizes.get(draft) or not sizes.get(model) or sizes[draft] > DRAFT_SHARE * sizes[model]:
        return False
    try:
        one, other = engine._model_file(model), engine._model_file(draft)
    except ValueError:
        return False
    return gguf_header.same_words(_words(one), _words(other))


_vocabularies = {}  # path -> ((time, size), its vocabulary): a hundred thousand words, read once


def _words(path):
    try:
        stat = path.stat()
    except OSError:
        return {}
    stamp = (stat.st_mtime_ns, stat.st_size)
    kept = _vocabularies.get(str(path))
    if not kept or kept[0] != stamp:
        kept = _vocabularies[str(path)] = (stamp, gguf_header.vocabulary(path))
    return kept[1]


def drafts(engine, model):
    """The installed models that can guess for this one, the lightest first."""
    sizes = engine.models()["tailles"]
    return sorted((name for name in sizes if suits(engine, model, name)), key=lambda name: sizes[name])


def _checked_draft(engine, model, draft, most=None):
    """The options of this draft model, else `TuningError` with the reason."""
    engine._model_file(model)  # an unknown model says so
    reason = no_draft(engine, model)
    if reason:
        raise tuning.TuningError(reason)
    if not suits(engine, model, draft):
        raise tuning.TuningError(
            _t("« {} » ne peut pas aider ce modèle : il faut un modèle bien plus petit, de la même famille.").format(
                draft
            )
        )
    return {"brouillon": draft, **({"brouillon_max": most} if most else {})}


def set_draft(engine, model, draft, most=None):
    """Keep this draft model for `model` without measuring it, or none ("")."""
    from .llamacpp_engine import configure

    options = _checked_draft(engine, model, draft, most) if draft else {}
    entries = options_kept(engine)
    entry = entries.pop(model, {})
    if options or entry.get("brouillon"):  # else nothing changes, the figures measured included
        others = {key: value for key, value in clean(entry).items() if key not in ("brouillon", "brouillon_max")}
        entry = clean({**others, **options})
        entry = entry and {**entry, "date": time.strftime("%Y-%m-%d")}
    if entry:
        entries[model] = entry
    configure("llamacpp", **{SETTING: entries})
    _allow(model)
    engine.stop()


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
    if experts_cached(engine, path):
        # llama.cpp then chooses how much is read at once itself, from the memory left: only the share is to be measured
        changes = [{"partage": share} for share in SHARES] if "--moe-cache-cpu-share" in help_text else []
    else:
        changes = [{"ubatch": size} for size in BATCHES] if "--ubatch-size" in help_text else []
    if command_line.lists_type(help_text, command_line.MTP_TYPE) and gguf_header.guesses_ahead(path):
        changes.append({"mtp": True})
    draft = (options_kept(engine).get(model) or {}).get("brouillon")
    if draft and not no_draft(engine, model) and suits(engine, model, draft):
        changes.append(_draft_change(clean(options_kept(engine)[model])))
    if not changes:
        raise tuning.TuningError(_t("Cette version de llama-server n'a rien à régler pour ce modèle : mets-la à jour."))
    return changes


def experts_cached(engine, path):
    """Does this model start with its experts in the memory and the busiest ones on the card (`--moe-cache-fit`)?"""
    from . import fit_assistant

    if engine.config().get("placement_planifie", True) is False or not engine.expert_cache_possible():
        return False
    try:
        plan = fit_assistant.launch_plan(engine, path, WINDOW)
    except Exception:  # noqa: BLE001 — no plan: the usual start, which has no cache
        return False
    return bool(plan and plan["expert_cache"] and plan["ram"]["experts"] and plan["vram"]["overhead"])


def _draft_change(options):
    """The change that tries the draft model of these options, over what was kept before it."""
    return {"mtp": False, **{key: options[key] for key in ("brouillon", "brouillon_max") if key in options}}


def start(engine, model, busy, draft="", most=None):
    """Start the search in the background; the engine is claimed first, as `llamacpp_tuning.start` does.

    With `draft`, that draft model alone is tried, against the options in use without one: it is kept when it is faster and
    taken away when it is not, which is what the person asked for."""
    base = {}
    if draft:
        changes = [_draft_change(_checked_draft(engine, model, draft, most))]
        base = clean({k: v for k, v in (options_kept(engine).get(model) or {}).items() if k != "brouillon"})
    else:
        changes = check(engine, model)
    current = int(engine.config().get("n_cpu_moe") or 0)
    tuning.claim(model, current, busy, genre="options")
    tuning.launch(_run, engine, model, changes, base, draft)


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
    if change.get("brouillon"):
        return write >= GAIN and (read is None or read >= DRAFT_LOSS)
    if "mtp" in change or "partage" in change:
        return write >= GAIN and (read is None or read >= LOSS)
    return read is not None and read >= GAIN and write >= LOSS


def _run(engine, model, changes, base=None, draft=""):
    from .llamacpp_engine import llamacpp

    trials, best, kept, applied = [], None, dict(base or {}), options_kept(engine)
    llamacpp.SERVER["essai_fil"] = threading.get_ident()
    began, longest = time.monotonic(), 0.0
    try:
        for change in [{}, *changes]:
            late = best and not draft and time.monotonic() - began + longest >= BUDGET_S
            if tuning.STATE["arret"] or late:
                break
            tried, options = time.monotonic(), clean({**kept, **change})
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
        if draft and best and not tuning.STATE["arret"]:
            # Before the engine is given back, so that the next message starts it with what was decided.
            if kept.get("brouillon"):
                _keep(engine, model, {"options": kept, "avant": trials[0], "apres": best})
            else:
                set_draft(engine, model, "")
    finally:
        llamacpp.SERVER.update(essai_moe=None, essai_options=None, essai_fil=None)
        engine.stop()
    with tuning._lock:
        stopped, cut = tuning.STATE["arret"], tuning.STATE["interrompue"]
        tuning.STATE.update(
            etat="arrete" if stopped else "fini",
            meilleur=None
            if stopped or not kept or kept == (base or {})
            else {"options": kept, "avant": trials[0], "apres": best},
            conseil=_draft_advice(trials, kept, best, draft)
            if draft and not stopped and best
            else _advice(trials, kept, best, stopped, cut, model in applied),
            fin=time.time(),
        )


def _draft_advice(trials, kept, best, draft):
    """What the measure of one draft model gave, and what was done with it."""
    last = trials[-1]
    if last["erreur"] or len(trials) < 2:
        return _t("llama.cpp n'a pas démarré avec « {} » : il n'est pas gardé.").format(draft)
    before, after = trials[0]["ecriture"], last["ecriture"]
    if kept.get("brouillon"):
        return _t("Avec « {} », il écrit {} fois plus vite : gardé.").format(draft, _times(after / before))
    return _t("Avec « {} », il n'écrit pas plus vite ({} jetons par seconde, contre {}) : il n'est pas gardé.").format(
        draft, _comma(after), _comma(before)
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
    return _comma(round(ratio, 1))


def _comma(figure):
    from .i18n import language

    text = f"{figure:.1f}"
    return text if language() == "en" else text.replace(".", ",")


def options_kept(engine):
    """{model: entry} of the options the person applied."""
    entries = engine.config().get(SETTING)
    return {name: entry for name, entry in entries.items() if clean(entry)} if isinstance(entries, dict) else {}


def apply(engine):
    """Keep what the last search proposes, for its model; the server takes it at its next start."""
    with tuning._lock:
        state = dict(tuning.STATE)
    if state["genre"] != "options" or not isinstance(state["meilleur"], dict):
        raise tuning.TuningError(_t("Il n'y a rien à appliquer : lance d'abord la recherche."))
    _keep(engine, state["modele"], state["meilleur"])


def _keep(engine, model, found):
    from .llamacpp_engine import configure

    entry = {
        **clean(found["options"]),
        "avant": {k: found["avant"][k] for k in ("ecriture", "lecture")},
        "apres": {k: found["apres"][k] for k in ("ecriture", "lecture")},
        "date": time.strftime("%Y-%m-%d"),
        "version": str(engine.status().get("version") or ""),
    }
    configure("llamacpp", **{SETTING: {**options_kept(engine), model: entry}})
    _allow(model)
    engine.stop()


def forget(engine, model):
    """Back to Lutin's own settings for this model."""
    from .llamacpp_engine import configure

    entries = options_kept(engine)
    if entries.pop(model, None) is not None:
        configure("llamacpp", **{SETTING: entries})
        engine.stop()


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _vocabularies)
