"""The engine bench and the engine recommendation.

The bench (`lutin bench-engines`, the page button) runs the SAME model (Ollama models are GGUF files that llama.cpp reads
as they are, under the same names) on every available engine. It measures the cold load, the first token, the writing
speed (tokens/s), the reading speed of the text sent, the memory taken (RAM, video memory) and the stability (successful
answers over several passes). The result is a readable, shareable JSON, with no path and no personal data. It never runs
on its own: the result is kept and marked "to run again" only when the hardware or an engine version changes.

The recommendation answers "which engine for this machine?" WITH ITS REASON: from the bench when there is one, otherwise
from general rules (marked as not measured). It downloads nothing.
Ground rule: with close performance (less than 10% apart), the simplest engine (Ollama) is kept; another one is recommended
only when it is clearly better AND stable."""

import hashlib
import json
import random
import re
import statistics
import threading
import time
from pathlib import Path

from . import memory_estimate, engines, gate
from .config import replace_retrying
from .i18n import t
from . import app_context as _context

VERSION = 1
PROMPT = "Écris un texte d'environ 150 mots sur la mer."
PASSES = {"rapide": 2, "approfondi": 5}
# an engine is recommended over the simplest one (Ollama) only above this gain
GAP_MIN = 0.10
SIMPLE = "ollama"
# OpenAI-compatible servers: only if installed (or with an address), and started; never an experimental engine (Colibri)
ENGINES_BENCH = (
    "ollama",
    "llamacpp",
    "exllamav3",
    "lmstudio",
    "openai",
)


# --------------------------------------------------------------------------- measuring one engine


def _count(events, clock):
    """Walks through an event stream and returns (tokens, writing duration, first token in s, final event).

    The engine's own figures are used when it gives them; otherwise they are counted with the clock."""
    start = clock()
    first, last, chunks, end = None, None, 0, {}
    for event in events:
        if event.get("error"):
            raise RuntimeError(str(event["error"]))
        message = event.get("message") or {}
        if message.get("content") or message.get("thinking"):
            if first is None:
                first = clock()
            last = clock()
            chunks += 1
        if event.get("done"):
            end = event
    if first is None:
        raise RuntimeError(t("aucun texte reçu"))
    tokens = int(end.get("eval_count") or 0) or chunks
    duration = (end.get("eval_duration") or 0) / 1e9 or max(1e-6, last - first)
    return {
        "jetons": tokens,
        "duree": duration,
        "premier": first - start,
        "lu": int(end.get("prompt_eval_count") or 0),
        "duree_lecture": (end.get("prompt_eval_duration") or 0) / 1e9,
    }


def one_pass(moteur, model, ctx, clock=time.monotonic):
    """One measure pass: a streamed chat request with the fixed prompt. Returns what `_count` measured."""
    body = {
        "model": model,
        "messages": [{"role": "user", "content": PROMPT}],
        "stream": True,
        "options": {"temperature": 0, "num_predict": 200, "num_ctx": ctx},
    }
    with gate.chat_stream(moteur, body, 300, gate.MEASURING) as stream:
        return _count(stream, clock)


def measure(moteur, model, mode="rapide", ctx=4096, clock=time.monotonic, memoire=None, estime_go=None):
    """Measures ONE engine with ONE model. Never raises: a failure is recorded in `erreurs` and `ok` is false.

    `memoire()` returns {ram, vram} (bytes) after the passes, or None."""
    from .engine_metrics import display_name

    result = {
        "id": moteur.id,
        "nom": display_name(moteur),
        "modele": model,
        "version": str(moteur.status().get("version") or ""),
        "ok": False,
        "passes": 0,
        "erreurs": [],
        "charge_s": None,
        "premier_jeton_s": None,
        "tok_s": None,
        "lecture_tok_s": None,
        "ram": None,
        "vram": None,
    }
    start = clock()
    try:
        # the first request loads the model: its time is the cold load
        cold = one_pass(moteur, model, ctx, clock)
        result["charge_s"] = round(clock() - start - cold["duree"], 1)
        result["passes"] += 1
    except Exception as e:  # noqa: BLE001 (an engine failure is a bench result, not a bench error)
        result["erreurs"].append(str(e)[:200])
        return result
    speeds, firsts, readings = [], [], []
    for _ in range(PASSES.get(mode, PASSES["rapide"])):
        try:
            p = one_pass(moteur, model, ctx, clock)
        except Exception as e:  # noqa: BLE001
            result["erreurs"].append(str(e)[:200])
            continue
        result["passes"] += 1
        if p["jetons"] >= 5:
            speeds.append(p["jetons"] / p["duree"])
        firsts.append(p["premier"])
        if p["lu"] >= 20 and p["duree_lecture"] > 0:
            readings.append(p["lu"] / p["duree_lecture"])
    if speeds:
        result["tok_s"] = round(statistics.median(speeds), 1)
    if firsts:
        result["premier_jeton_s"] = round(statistics.median(firsts), 2)
    if readings:
        result["lecture_tok_s"] = round(statistics.median(readings))
    try:
        m = memoire() if memoire else None
    except Exception:  # noqa: BLE001
        m = None
    if m:
        result["ram"], result["vram"] = m.get("ram"), m.get("vram")
        if estime_go and (m.get("ram") or m.get("vram")):
            measured = ((m.get("ram") or 0) + (m.get("vram") or 0)) / 1024**3
            # the pre-load estimate, compared with what was actually taken
            result["estimation"] = {
                "estime_go": estime_go,
                "mesure_go": round(measured, 1),
                "ecart_pct": memory_estimate.gap(estime_go, measured),
            }
    result["ok"] = bool(speeds) and not result["erreurs"]
    return result


# Words sent to see how fast a long text is read: about 500, then 3,000 tokens (a conversation that has gone on a while).
READ_WORDS = (400, 2400)
READ_MAX_S = 60  # the longer one is not tried when it would take more
_WORDS = [
    "the",
    "garden",
    "wall",
    "was",
    "painted",
    "in",
    "spring",
    "and",
    "the",
    "old",
    "gate",
    "still",
    "opens",
    "on",
    "a",
    "quiet",
    "road",
    "near",
    "the",
    "river",
]


def random_words(words):
    """A text of plain words that no engine has read before: a text already read comes from its cache, in no time."""
    chosen = random.Random()  # seeded by the system: the clock gives the same value twice in a row on Windows
    return " ".join(chosen.choice(_WORDS) for _ in range(words))


def reading(moteur, model, ctx, clock=time.monotonic):
    """How fast this engine reads a long text before its first word: [{"jetons", "tok_s"}], the shorter text first. Empty
    when the engine does not say what it read, or refuses. The writing speed says nothing of it, and with a model spread
    over the memory it is what one waits for."""
    found = []
    for words in READ_WORDS:
        if found and words * 1.3 / found[-1]["tok_s"] > READ_MAX_S:
            break
        body = {
            "model": model,
            "messages": [{"role": "user", "content": random_words(words)}],
            "stream": True,
            "options": {"temperature": 0, "num_predict": 4, "num_ctx": ctx},
        }
        start, first, end = clock(), None, {}
        with gate.chat_stream(moteur, body, 300, gate.MEASURING) as stream:
            for event in stream:
                first = first or clock()
                if event.get("error"):
                    return found
                if event.get("done"):
                    end = event
        tokens = int(end.get("prompt_eval_count") or 0)
        if not end.get("prompt_count_without_cached"):
            tokens -= int(end.get("prompt_cached_count") or 0)
        took = (end.get("prompt_eval_duration") or 0) / 1e9 or (first or start) - start
        if tokens < words / 2 or took <= 0:  # it says nothing, or did not read it all
            break
        found.append({"jetons": tokens, "tok_s": round(tokens / took, 1)})
    return found


def memory_of_engine(ident, model):
    """Memory taken by this engine for this model, from loaded_resources: {ram, vram}."""
    from . import loaded_resources as rc

    if ident == "ollama":
        for loaded in rc.loaded_ollama():
            if loaded["nom"] == model:
                return {"ram": loaded["ram"], "vram": loaded["vram"]}
    elif ident == "llamacpp":
        for loaded in rc.loaded_llamacpp():
            return {"ram": loaded["ram"], "vram": loaded["vram"]}
    return None


def free(autres, model):
    """Before measuring an engine, the others are unloaded: memory and the graphics card belong to it alone,
    so the comparison is fair.

    `modele`: a name, or {engine: its model} (the same model has a different name in each engine)."""
    from . import loaded_resources as rc

    for ident in autres:
        name = model.get(ident, "") if isinstance(model, dict) else model
        try:
            if ident == "ollama":
                rc.unload("ollama:" + name)
            elif ident == "llamacpp":
                rc.unload("llamacpp")
        except ValueError:
            pass


# --------------------------------------------------------------------------- the full bench, storage, fingerprint

GENERIC = {"instruct", "chat", "it", "latest", "gguf", "exl3", "exl2", "base", "hf", "ai"}
RE_QUANTIFICATION = re.compile(r"^(i?q\d.*|\d+(\.\d+)?bpw|f16|bf16|fp16|fp8|int[48]|mlx)$")
RE_SIZE = re.compile(r"^\d+(\.\d+)?[bm]$")


def _tokens(name):
    """The words of a model name, without the publisher, the quantization or the extension.

    "qwen3:8b" gives {qwen3, 8b}; "Qwen3-8B-Q4_K_M.gguf" gives {qwen3, 8b}."""
    name = str(name).lower().rsplit("/", 1)[-1]
    name = re.sub(r"\.(gguf|safetensors)$", "", name)
    words = [w for w in re.split(r"[^a-z0-9.]+", name) if w]
    return {w for w in words if w not in GENERIC and not RE_QUANTIFICATION.match(w)}


def equivalent(model, installes):
    """The model of an engine that matches `modele`: the same name, otherwise the same family and the same size
    according to the name ("qwen3:8b" ~ "Qwen3-8B-Q4_K_M"). None if nothing matches."""
    if model in installes:
        return model
    wanted = _tokens(model)
    sizes = {w for w in wanted if RE_SIZE.match(w)}
    if not wanted or not sizes:
        # without a size in the name we do not guess: a bare "qwen3" can be any size
        return None
    candidates = [n for n in installes if wanted <= _tokens(n)]
    return min(candidates, key=lambda n: (len(n), n)) if candidates else None


def available(model):
    """The engines that can run this model (or its equivalent) NOW.

    Returns [(engine, reason for absence or '', model to use with it)] for each engine of the bench."""
    out = []
    for ident in ENGINES_BENCH:
        engine = engines.ENGINES.get(ident)
        if engine is None:
            continue
        try:
            status = engine.status()
            if ident == "openai" and not (engine.address() if hasattr(engine, "address") else ""):
                # no server set: nothing to compare, nothing to show
                continue
            if ident in engines.MANAGED_SERVERS and not status.get("installe"):
                # a server Lutin knows how to install, but which is not installed: nothing to compare either
                continue
            models = engine.models()
        except Exception as e:  # noqa: BLE001
            out.append((engine, str(e)[:120], model))
            continue
        found = equivalent(model, models.get("installes", []))
        if not status.get("installe"):
            out.append((engine, t("pas installé"), model))
        elif (ident == "openai" or ident in engines.MANAGED_SERVERS) and not status.get("actif"):
            out.append((engine, t("pas démarré"), model))
        elif found is None:
            out.append((engine, t("n'a ni ce modèle ni un équivalent"), model))
        elif ident == "ollama" and not models.get("actif"):
            out.append((engine, t("ne répond pas"), found))
        else:
            out.append((engine, "", found))
    return out


def digest(profil, versions):
    """What makes a result stale: the hardware (processor, memory, cards) and the version of each engine."""
    gpus = sorted(f"{g.nom}:{g.vram_go:g}" for g in (getattr(profil, "gpus", None) or []))
    base = {
        "cpu": getattr(profil, "cpu", ""),
        "ram": round(getattr(profil, "ram_go", 0)),
        "gpus": gpus,
        "moteurs": dict(sorted(versions.items())),
    }
    return hashlib.sha1(json.dumps(base, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def current_versions():
    """The version of each engine of the bench, now ('' when it is unknown)."""
    versions = {}
    for ident in ENGINES_BENCH:
        engine = engines.ENGINES.get(ident)
        if engine is not None:
            try:
                versions[ident] = str(engine.status().get("version") or "")
            except Exception:  # noqa: BLE001
                versions[ident] = ""
    return versions


def compare(
    model,
    mode="rapide",
    profil=None,
    ctx=4096,
    progression=None,
    clock=time.monotonic,
    memoire=memory_of_engine,
    liberer_autres=free,
    date=None,
):
    """Compares the engines available on this model. Returns the full result (never raises).

    `progression(text, index, total)` is called before each measure."""
    from .engine_metrics import display_name

    available_engines = available(model)
    ready = [(engine, found) for engine, reason, found in available_engines if not reason]
    result = {
        "version": VERSION,
        "date": date or time.strftime("%Y-%m-%dT%H:%M:%S"),
        "modele": model,
        "mode": mode,
        "machine": profil.resume() if profil else "",
        "ctx": ctx,
        "ignores": [
            {"id": engine.id, "nom": display_name(engine), "raison": reason}
            for engine, reason, _ in available_engines
            if reason
        ],
        "moteurs": [],
    }
    estime_go = None
    try:
        # what the pre-load estimate announced for this model (compared later with the measure)
        from . import core

        card = next((x for x in core._CATALOGUE["modeles"] if x["id"] == model), None)
        if card and profil:
            estime_go = memory_estimate.estimate(card, ctx, profil)["total_go"]
    except Exception:  # noqa: BLE001 (a bonus)
        estime_go = None
    model_by_engine = {engine.id: found for engine, found in ready}
    for index, (engine, found) in enumerate(ready):
        if progression:
            progression(t("Mesure de {}").format(display_name(engine)), index, len(ready))
        if len(ready) > 1:
            liberer_autres([x.id for x, _ in ready if x.id != engine.id], model_by_engine)
        result["moteurs"].append(
            measure(
                engine,
                found,
                mode,
                ctx,
                clock,
                lambda engine=engine, found=found: memoire(engine.id, found),
                estime_go=estime_go,
            )
        )
    result["empreinte"] = digest(profil, {m["id"]: m["version"] for m in result["moteurs"]}) if profil else ""
    result["recommandation"] = recommend(profil, banc=result)
    return result


STATE = {"en_cours": False, "etape": "", "erreur": ""}


LAUNCH_LOCK = threading.Lock()


def launch(model, mode, dossier, profil, **options):
    """Starts the comparison in a thread (only one at a time). The result is kept in `dossier`.

    Raises ValueError if a comparison is already running or if no model is chosen."""
    if not model:
        raise ValueError(t("Aucun modèle à mesurer."))
    if mode not in PASSES:
        raise ValueError(t("Mode inconnu."))
    available_engines = available(model)
    # comparing means at least two: with a single engine there is nothing to compare
    if sum(1 for _, reason, _p in available_engines if not reason) < 2:
        from .engine_metrics import display_name

        raise ValueError(
            t(
                "Pour comparer, il faut au moins deux moteurs prêts qui ont ce modèle ou un équivalent (même famille et même taille). Pour l'instant : {}"
            ).format(
                " ; ".join(
                    "{} : {}".format(display_name(engine), reason or t("prêt"))
                    for engine, reason, _p in available_engines
                )
                or "?"
            )
        )
    # check then reserve in one step: two simultaneous requests do not start two comparisons
    with LAUNCH_LOCK:
        if STATE["en_cours"]:
            raise ValueError(t("Une comparaison est déjà en cours."))
        STATE.update(en_cours=True, etape=t("démarrage…"), erreur="")

    def work():
        try:
            result = compare(
                model,
                mode,
                profil,
                progression=lambda text, index, total: STATE.update(etape=f"{text} ({index + 1}/{total})"),
                **options,
            )
            if result["moteurs"]:
                save(dossier, result)
            else:
                STATE["erreur"] = t("Aucun moteur ne peut faire tourner « {} » : {}").format(
                    model,
                    " ; ".join("{} : {}".format(item["nom"], item["raison"]) for item in result["ignores"]) or "?",
                )
        except Exception as e:  # noqa: BLE001 (the failure is shown on the page)
            STATE["erreur"] = str(e)[:300]
        finally:
            STATE.update(en_cours=False, etape="")

    threading.Thread(target=work, daemon=True, name="bench-moteurs").start()


def view(dossier, model, profil, docker=False):
    """What the page shows: the last result for this model, whether it is to run again, the recommendation
    (with its reason) and the state of a running comparison."""
    from .engine_metrics import display_name

    result = read(dossier).get(model)
    stale = needs_rerun(result, profil, current_versions()) if result else False
    bench = result if result and not stale else None
    try:
        available_engines = available(model) if model else []
    except Exception:  # noqa: BLE001 (a bonus for the page)
        available_engines = []
    return {
        "modele": model,
        "resultat": result,
        "a_refaire": stale,
        "recommandation": recommend(profil, banc=bench, docker=docker, modele_installe=bool(model)),
        "comparables": sum(1 for _, reason, _p in available_engines if not reason),
        "disponibilite": [
            {"nom": display_name(engine), "raison": reason, "modele": found if not reason else ""}
            for engine, reason, found in available_engines
        ],
        "en_cours": STATE["en_cours"],
        "etape": STATE["etape"],
        "erreur": STATE["erreur"],
    }


def needs_rerun(resultat, profil, versions):
    """True if the hardware or an engine version changed since this result (or if there is none)."""
    if not resultat or not resultat.get("empreinte"):
        return True
    seen = {m["id"]: m["version"] for m in resultat.get("moteurs", [])}
    return resultat["empreinte"] != digest(profil, {k: versions.get(k, "") for k in seen})


def _file(folder):
    return Path(folder) / "bench_moteurs.json"


def read(dossier):
    """The stored results, one entry per model ({} if the file is missing or damaged)."""
    try:
        data = json.loads(_file(dossier).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(dossier, resultat):
    """Keeps the last result of each model (the file stays small)."""
    everything = read(dossier)
    everything[resultat["modele"]] = resultat
    path = _file(dossier)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(everything, ensure_ascii=False, indent=1), encoding="utf-8")
    replace_retrying(tmp, path)


def export(resultat):
    """The result to share: neither path nor user name (the machine is described by its hardware only)."""
    return json.dumps({k: v for k, v in resultat.items() if k != "recommandation"}, ensure_ascii=False, indent=1)


def readable(resultat):
    """The result in a few lines of text."""
    lines = [t("Modèle : {} · {} · {}").format(resultat["modele"], resultat.get("machine") or "?", resultat["mode"])]
    for entry in resultat["moteurs"]:
        if entry["ok"]:
            lines.append(
                t("  {} : {} jetons/s · premier jeton {} s · chargement {} s{}").format(
                    entry["nom"]
                    + (
                        " (" + entry["modele"] + ")"
                        if entry.get("modele") and entry["modele"] != resultat["modele"]
                        else ""
                    ),
                    entry["tok_s"],
                    entry["premier_jeton_s"],
                    entry["charge_s"],
                    t(" · mémoire vidéo {} Go").format(round(entry["vram"] / 1024**3, 1)) if entry.get("vram") else "",
                )
            )
        else:
            lines.append(t("  {} : échec ({})").format(entry["nom"], (entry["erreurs"] or ["?"])[0]))
    lines.extend(
        t("  {} : non mesuré ({})").format(item["nom"], item["raison"]) for item in resultat.get("ignores", [])
    )
    rec = resultat.get("recommandation")
    if rec:
        lines.append(t("Recommandation : {} — {}").format(rec["nom"], rec["raison"]))
    return "\n".join(lines)


# --------------------------------------------------------------------------- the recommendation


def _name(ident):
    """The display name of an engine, or its id when it is unknown."""
    engine = engines.ENGINES.get(ident)
    return engine.name if engine else ident


def _from_the_bench(bench):
    """The recommendation from the bench: the fastest engine, unless it is not clearly faster than the simplest
    one (see GAP_MIN). None when fewer than two engines were measured."""
    good = [m for m in bench.get("moteurs", []) if m.get("ok") and m.get("tok_s")]
    if len(good) < 2:
        return None
    simple = next((m for m in good if m["id"] == SIMPLE), None)
    best = max(good, key=lambda m: m["tok_s"])
    if simple is None or best["id"] == SIMPLE:
        choice, other = best, next((m for m in good if m["id"] != best["id"]), None)
        reason = t("mesuré sur cette machine avec {} : {} jetons/s contre {} jetons/s").format(
            bench["modele"], choice["tok_s"], other["tok_s"]
        )
    elif best["tok_s"] >= simple["tok_s"] * (1 + GAP_MIN):
        choice = best
        reason = t("mesuré sur cette machine avec {} : {} jetons/s contre {} jetons/s pour {} ({:+.0f} %)").format(
            bench["modele"],
            best["tok_s"],
            simple["tok_s"],
            simple["nom"],
            100 * (best["tok_s"] / simple["tok_s"] - 1),
        )
    else:
        choice = simple
        reason = t(
            "mesuré sur cette machine avec {} : écart sous {} % ({} contre {} jetons/s), on garde le plus simple"
        ).format(bench["modele"], round(GAP_MIN * 100), simple["tok_s"], best["tok_s"])
    return {
        "moteur": choice["id"],
        "nom": choice["nom"],
        "raison": reason,
        "source": "banc",
        "theorique": False,
        "limites": [],
        "espace_go": None,
    }


def recommend(profil, banc=None, docker=False, modele_installe=True):
    """{moteur, nom, raison, source (banc | regles), theorique, limites, espace_go}: the engine advised for this
    machine, and why. The bench, if it compared two engines, wins. Otherwise general rules, presented as such
    (not measured here): the bench is suggested to decide."""
    if banc:
        r = _from_the_bench(banc)
        if r:
            return r
    theoretical = not modele_installe
    prefix = t("règle générale (pas encore mesuré ici) : ")
    gpu = profil.gpu_principal() if profil else None
    if gpu and gpu.fabricant == "nvidia" and gpu.vram_go >= 6:
        return {
            "moteur": SIMPLE,
            "nom": _name(SIMPLE),
            "source": "regles",
            "theorique": theoretical,
            "espace_go": 4,
            "limites": [
                t(
                    "llama.cpp (CUDA) peut être un peu plus rapide, surtout avec les modèles à experts : lance le banc pour le savoir sur ta machine"
                ),
                t(
                    "ExLlamaV3 (Modèles › Moteurs) peut être encore plus rapide avec des modèles EXL3 très compressés : installe-le puis mesure-le"
                ),
            ],
            "raison": prefix
            + t("carte NVIDIA avec {} Go : Ollama l'utilise très bien et reste le plus simple").format(
                round(gpu.vram_go)
            ),
        }
    if gpu and gpu.fabricant in ("amd", "intel") and gpu.vram_go >= 6:
        return {
            "moteur": "llamacpp",
            "nom": _name("llamacpp"),
            "source": "regles",
            "theorique": theoretical,
            "espace_go": 1,
            "limites": [t("Ollama peut aussi utiliser cette carte selon le pilote : lance le banc pour comparer")],
            "raison": prefix
            + t(
                "carte {} : llama.cpp (Vulkan) la prend en charge sur toutes les machines, avec un programme léger"
            ).format(gpu.fabricant.upper()),
        }
    if profil and getattr(profil, "gpus_integrees", None) and profil.gpus_integrees():
        return {
            "moteur": SIMPLE,
            "nom": _name(SIMPLE),
            "source": "regles",
            "theorique": theoretical,
            "espace_go": 4,
            "limites": [
                t(
                    "une carte intégrée peut accélérer llama.cpp (Vulkan) ou non selon le processeur : lance le banc pour trancher"
                )
            ],
            "raison": prefix
            + t(
                "carte graphique intégrée au processeur : les deux moteurs tournent surtout sur le processeur, on garde le plus simple"
            ),
        }
    return {
        "moteur": SIMPLE,
        "nom": _name(SIMPLE),
        "source": "regles",
        "theorique": theoretical,
        "espace_go": 4,
        "limites": [
            t(
                "sans carte graphique, tout dépend de la mémoire vive et des cœurs : les modèles de 7 à 8 milliards de paramètres sont lents"
            )
        ],
        "raison": prefix
        + t("pas de carte graphique utilisable : Ollama est le plus simple, llama.cpp donne des résultats voisins"),
    }


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, STATE, initial=True)
