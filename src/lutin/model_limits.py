"""How far a model really follows here, and whether thinking helps it (3.0, E.10).

A model announces a context length; the length at which it still finds what it was told is often much shorter, and the
conversation is then kept at a size where the beginning is present but forgotten. The announced figure says nothing of it,
so it is measured, on this machine and this engine, with two questions a program can check:

- **how far it follows**: three codes are hidden near the start, the middle and the end of a text never read before, twice as
  long each time. The last length where it gives the three back is the useful one; the conversation is kept to it
  (`agent.context.effective_window`), so its beginning is summarised instead of being forgotten in silence;
- **whether thinking pays**: eight short problems with one right answer each, asked with and without. It is advice in words:
  nothing is switched.

A length that was not tried is not a limit. A measure can be ignored for a model, and taken again. It shares the state of
`engine_metrics`: one measure at a time, never during an answer."""

import json
import random
import re
import threading
import time
from pathlib import Path

from . import app_context as _context
from . import engine_bench, engine_metrics, engines, gate
from .config import replace_retrying
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

FILE = "limites_modeles.json"
SIZES = (4096, 8192, 16384, 32768, 65536)  # tokens of text
TEXT_SHARE = 0.85  # of the window at most: the answer needs the rest
WORDS_PER_TOKEN = 0.95  # the words of the text are short and common: about one token each
ANSWER, ANSWER_THINKING = 120, 2048  # a model that thinks may do it even when asked not to
READ_MAX_S = 120  # a text predicted to take longer is not tried
THINK_BUDGET_S = 240
THINK_LEAST = 5  # questions asked both ways, below which nothing is concluded
THINK_GAIN = 2  # right answers more, from which thinking is worth its time
CODES = (("bleu", 0.08), ("rouge", 0.5), ("vert", 0.92))

# (question, what the last line must hold): each answer was computed apart, tests/test_model_limits.py does it again
PROBLEMS = (
    ("Un train part à 8 h 47 et roule 2 h 38. À quelle heure arrive-t-il ? Réponds au format HH:MM.", "11:25"),
    ("Combien de nombres entiers de 1 à 100 sont divisibles par 3 ou par 7 ?", "43"),
    ("Un article coûte 80 euros. Son prix baisse de 25 %, puis augmente de 10 %. Combien coûte-t-il ?", "66"),
    ("Quel est le reste de la division de 7 puissance 5 par 13 ?", "11"),
    (
        "J'ai 4 boîtes de 12 œufs. J'en casse 6, puis je donne un tiers de ceux qui restent. Combien m'en reste-t-il ?",
        "28",
    ),
    ("Combien de jours y a-t-il du 17 mars au 5 mai, sans compter le 17 mars ?", "49"),
    ("Que vaut s après : s = 0 ; pour i de 1 à 10 : si i est impair, s = s + i * i ; sinon s = s - i ?", "135"),
    (
        "Anne est plus grande que Bob, Chloé plus petite que Bob, David plus grand qu'Anne. Qui est troisième en partant du plus grand ?",
        "bob",
    ),
)

PROGRESS = {"moteur": "", "modele": "", "etape": "", "essais": [], "arret": False, "termine": False}
_read = {"stamp": None, "entries": {}}
_lock = threading.Lock()


class _Stopped(Exception):
    """The person ended the measure."""


# ---------------------------------------------------------------------------------------------------- what is kept


def _key(engine_id, model):
    return f"{engine_id}|{model}"


def _entries():
    """{"engine|model": entry}; the file is read again only when it changed (asked at every answer)."""
    path = Path(_m.DATA) / FILE
    try:
        stat = path.stat()
    except OSError:
        return {}
    stamp = (str(path), stat.st_mtime_ns, stat.st_size)
    if _read["stamp"] != stamp:
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = {}
        entries = {k: v for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}
        _read.update(stamp=stamp, entries=entries)
    return _read["entries"]


def _write(change):
    with _lock:
        entries = dict(_entries())
        change(entries)
        path = Path(_m.DATA) / FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
        replace_retrying(tmp, path)
        _read["stamp"] = None


def of_model(engine_id, model):
    """The last measure of this model on this engine, or None."""
    return _entries().get(_key(engine_id, model))


def window_of(engine_id, model):
    """The window (tokens) to keep a conversation of this model to, or None: not measured, ignored, or never lost."""
    entry = of_model(engine_id, model)
    if not entry or entry.get("ignore") is True:
        return None
    window = entry.get("fenetre")
    return window if isinstance(window, int) and not isinstance(window, bool) and window > 0 else None


def ignore(engine_id, model, ignored):
    """Keep the measure but stop (or start again) following it. LookupError when there is none."""

    def change(entries):
        entries[_key(engine_id, model)] = {**entries[_key(engine_id, model)], "ignore": bool(ignored)}

    if of_model(engine_id, model) is None:
        raise LookupError(model)
    _write(change)


# ----------------------------------------------------------------------------------------------------- the measure


def _ask(engine, model, text, window, tokens, think=False):
    """(answer, stats, seconds) of one question; raises on an error of the engine."""
    body = {
        "model": model,
        "messages": [{"role": "user", "content": text}],
        "stream": True,
        "think": think,
        "options": {"temperature": 0, "num_predict": tokens, "num_ctx": window},
    }
    began, said, end = time.monotonic(), [], {}
    with gate.chat_stream(engine, body, 300, gate.MEASURING) as stream:
        for event in stream:
            if PROGRESS["arret"]:
                raise _Stopped()
            if event.get("error"):
                raise ValueError(str(event["error"])[:300])
            said.append(str((event.get("message") or {}).get("content") or ""))
            if event.get("done"):
                end = event
    # a model that thinks in its text all the same: only what follows counts
    answer = re.sub(r"(?s)<think>.*?(?:</think>|$)", "", "".join(said)).strip()
    return answer, end, time.monotonic() - began


def _hidden(tokens):
    """(text, codes): a text of about `tokens` tokens that hides one code per safe, at three depths."""
    words = engine_bench.random_words(int(tokens * WORDS_PER_TOKEN)).split(" ")
    chosen = random.SystemRandom()
    codes = {colour: str(chosen.randrange(10000, 99999)) for colour, _depth in CODES}
    for colour, depth in reversed(CODES):  # from the end: the places before it do not move
        words.insert(int(len(words) * depth), f".\nLe code du coffre {colour} est {codes[colour]}.\n")
    question = "\n\nDans le texte ci-dessus, quels sont les codes des coffres bleu, rouge et vert ? Donne seulement les trois codes."
    return "Lis ce texte.\n\n" + " ".join(words) + question, codes


def _follows(engine, model, window, note, answer_tokens=ANSWER):
    """The trials of the lengths, shortest first: [{"jetons", "trouves", "s"}], ended by the first length lost twice."""
    trials, pace = [], None
    for size in SIZES:
        if size > window * TEXT_SHARE or (pace and size / pace > READ_MAX_S):
            break
        best = None
        for _ in range(2):  # one miss may be chance: another text decides
            text, codes = _hidden(size)
            answer, stats, took = _ask(engine, model, text, window, answer_tokens)
            read = int(stats.get("prompt_eval_count") or 0)
            if read and read < size * 0.5:  # the engine cut the text: its window is smaller than asked
                return trials
            if (
                not answer or stats.get("done_reason") == "length"
            ):  # it was still thinking: it says nothing of its memory
                return trials
            found = [colour for colour, code in codes.items() if code in re.sub(r"[\s.,]", "", answer)]
            pace = (read or size) / max(took, 0.01)
            trial = {"jetons": read or size, "trouves": len(found), "s": round(took, 1)}
            best = trial if best is None or trial["trouves"] > best["trouves"] else best
            if len(found) == len(codes):
                break
        trials.append(best)
        note(trials)
        if best["trouves"] < len(CODES):
            break
    return trials


def useful(trials, share):
    """The window to keep a conversation to, from the trials: None when no length was lost, or when even the shortest
    was (a shorter conversation would not help: another model would). `share`: the part of a window a request may take."""
    held = [one["jetons"] for one in trials if one["trouves"] == len(CODES)]
    if not held or all(one["trouves"] == len(CODES) for one in trials):
        return None
    return int(max(held) / share) // 512 * 512


def _right(answer, expected):
    """Does the last line of the answer that says something hold the expected one?"""
    lines = [line for line in answer.lower().splitlines() if line.strip()]
    return bool(lines) and re.search(rf"(?<![\d:]){re.escape(expected)}(?!\d|[.,]\d*[1-9])", lines[-1]) is not None


def _thinking(engine, model, window, note):
    """{"questions", "sans", "avec", "sans_s", "avec_s"}: right answers and seconds without and with thinking."""
    counted = {"questions": 0, "sans": 0, "avec": 0, "sans_s": 0.0, "avec_s": 0.0}
    began = time.monotonic()
    for question, expected in PROBLEMS:
        if time.monotonic() - began > THINK_BUDGET_S:
            break
        text = question + "\nTermine par une dernière ligne qui contient seulement la réponse."
        pair = [_ask(engine, model, text, window, 2048, think) for think in (False, True)]
        counted["questions"] += 1
        for name, (answer, _stats, took) in zip(("sans", "avec"), pair, strict=True):
            counted[name] += _right(answer, expected)
            counted[name + "_s"] = round(counted[name + "_s"] + took, 1)
        note(counted)
    return counted


def verdict(thinking):
    """ "" (nothing can be said), "on" (thinking gives clearly more right answers) or "off" (it only takes time)."""
    if not thinking or thinking["questions"] < THINK_LEAST:
        return ""
    gain = thinking["avec"] - thinking["sans"]
    return "on" if gain >= THINK_GAIN else "off" if gain <= 0 else ""


def launch(engine, model, window, thinks, synchronous=False):
    """Measure this model in the background. ValueError when the engine is stopped, lacks the model or is measured."""
    if not engines.ready(engine.status()):
        raise ValueError(_t("Ce moteur ne répond pas : démarre-le d'abord (Modèles › Moteurs)."))
    if model not in (engine.models().get("installes") or []):
        raise ValueError(_t("Ce modèle n'est pas installé sur ce moteur : {}").format(str(model)[:60]))
    state = engine_metrics.STATE
    with engine_metrics.LOCK:
        if state["en_cours"]:
            raise ValueError(_t("Une mesure est déjà en cours : attends sa fin."))
        state.update(
            en_cours=True, moteur=engine_metrics.display_name(engine), modele=model, erreur="", debut=time.time()
        )
    PROGRESS.update(moteur=engine.id, modele=model, etape="longueur", essais=[], arret=False, termine=False)

    def work():
        try:
            _measure(engine, model, window, thinks)
        except _Stopped:
            pass  # nothing is kept of half a measure
        except Exception as error:  # noqa: BLE001  (never a trace in the page)
            state["erreur"] = str(error)[:200]
        finally:
            PROGRESS.update(etape="", termine=True)
            state["en_cours"] = False

    if synchronous:
        work()
    else:
        threading.Thread(target=work, daemon=True, name="mesure-limites").start()


def _measure(engine, model, window, thinks):
    from .agent.context import REQUEST_SHARE

    trials = _follows(
        engine,
        model,
        window,
        lambda done: PROGRESS.update(essais=[dict(one) for one in done]),
        ANSWER_THINKING if thinks else ANSWER,
    )
    if not trials:
        raise ValueError(_t("La mesure n'a pas abouti."))
    thinking = None
    if thinks:
        PROGRESS["etape"] = "reflexion"
        thinking = _thinking(engine, model, window, lambda counted: None)
    entry = {
        "date": time.strftime("%Y-%m-%d"),
        "version": str(engine.status().get("version") or ""),
        "fenetre_essayee": window,
        "essais": trials,
        "fenetre": useful(trials, REQUEST_SHARE),
        "reflexion": thinking,
    }
    _write(lambda entries: entries.update({_key(engine.id, model): entry}))


def stop():
    """End the measure under way at its next word. True when there was one."""
    if not (engine_metrics.STATE["en_cours"] and PROGRESS["modele"] and not PROGRESS["termine"]):
        return False
    PROGRESS["arret"] = True
    return True


def advice(entry):
    """What the measure says, in sentences."""
    if not entry:
        return []
    trials, said = entry.get("essais") or [], []
    held = max((one["jetons"] for one in trials if one["trouves"] == len(CODES)), default=0)
    if entry.get("fenetre"):
        said.append(
            _t(
                "Il retrouve tout jusqu'à {} jetons, puis il oublie. Les conversations sont résumées avant ce point."
            ).format(held)
        )
    elif held:
        said.append(_t("Il retrouve tout jusqu'à {} jetons, la plus grande longueur essayée.").format(held))
    elif trials:
        said.append(
            _t("Il perd déjà le fil d'un texte de {} jetons : pour les longs échanges, prends un autre modèle.").format(
                trials[0]["jetons"]
            )
        )
    thinking = entry.get("reflexion")
    found = verdict(thinking)
    if found == "on":
        said.append(
            _t("Réfléchir l'aide : {} bonnes réponses sur {} au lieu de {}.").format(
                thinking["avec"], thinking["questions"], thinking["sans"]
            )
        )
    elif found == "off":
        said.append(
            _t(
                "Réfléchir ne l'aide pas sur ces questions ({} bonnes réponses sur {} sans, {} avec) et prend plus de temps."
            ).format(thinking["sans"], thinking["questions"], thinking["avec"])
        )
    elif thinking:
        said.append(_t("Trop peu d'écart pour dire si réfléchir l'aide."))
    return said


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, PROGRESS, initial=True)
_context.register(__name__, _read, initial=True)
