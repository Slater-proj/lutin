"""Does a model suit THIS machine? One assessment per model, computed with the same rules as the automatic choice
(model_selection.py).

`judge` is a pure function (testable without hardware); the machine itself is detected at most once a minute (detection
launches programs), and never while a page is being displayed: until it is ready, there is simply no assessment.
"""

import threading
import time

from . import i18n as _i18n
from . import model_selection
from .i18n import t as _t
from . import app_context as _context

LEVELS = ("ideal", "bien", "limite", "trop_gros")
PROFILE_TTL_S = 120
# Context memory (MB per 1,000 tokens) of a model the catalogue does not know: a cautious estimate.
DEFAULT_KV_MB_PER_1K = 120
_state = {"profil": None, "quand": 0.0, "en_cours": False}
_lock = threading.Lock()


def pseudo_model(m):
    """The minimal data of a model outside the catalogue (added by hand, installed elsewhere): its size only."""
    return {"go": m.get("go") or 0, "kv_mo_1k": DEFAULT_KV_MB_PER_1K, "ctx_max": 32768, "params_b": 1, "actifs_b": 1}


# Free RAM, reserve included, below which an expert model partly in RAM is "limite".
MOE_RAM_COMFORT_GB = 4.0


def _gb(value):
    """A size in GB for a sentence of the page: one decimal, with the decimal comma in French ("13,2 Go").

    The page writes the other sizes the same way.
    """
    text = str(round(float(value), 1))
    return text.replace(".", ",") if _i18n.language() == "fr" else text


def judge(m, profil, ctx_voulu=0, experts_en_ram=True):
    """{niveau, texte}: ideal (wide margin), bien, limite (barely fits, reduced context, or partly on the CPU),
    trop_gros.

    `m`: at least `go`, and ideally the catalogue fields. `experts_en_ram`: the engine can keep the experts of an expert
    model in RAM (the `experts_in_ram` ability of the chosen engine).
    """
    if not m.get("go"):
        return {
            "niveau": "bien",
            "texte": _t("Taille inconnue : je ne peux pas dire si ce modèle convient à ta machine."),
        }
    full = dict(pseudo_model(m), **{k: v for k, v in m.items() if k in ("kv_mo_1k", "ctx_max", "params_b", "actifs_b")})
    full["go"] = m["go"]
    budget = profil.budget_go()
    free_ram = model_selection.ram_when_quiet(profil)
    fit = model_selection.best_context(full, budget, free_ram, experts_en_ram=experts_en_ram and not profil.sans_gpu())
    if (
        fit is None
        and not profil.sans_gpu()
        and model_selection.best_context(full, budget / 0.85, 0, experts_en_ram=False)
    ):
        return {
            "niveau": "limite",
            "texte": _t(
                "Tient presque entièrement sur la carte graphique, sans marge : ferme les autres programmes qui l'utilisent et garde une conversation courte."
            ),
        }
    if fit is None:
        needed = model_selection.required_memory_gb(full, model_selection.CTX_PLANCHER)
        if (
            model_selection.expert_share(full)
            and not profil.sans_gpu()
            and not experts_en_ram
            and model_selection.experts_split(full, model_selection.CTX_PLANCHER, budget, free_ram)
        ):
            return {
                "niveau": "trop_gros",
                "texte": _t(
                    "Trop gros pour la carte graphique avec ce moteur : il tiendrait en gardant ses experts en mémoire vive, ce que fait llama.cpp ou Ollama."
                ),
            }
        return {
            "niveau": "trop_gros",
            "texte": _t("Trop gros pour ta machine : il demande environ {} Go et tu en as {} d'utilisables.").format(
                _gb(needed), _gb(budget)
            ),
        }
    ctx, needed, fits = fit
    if fits == "partiel":
        # Only an expert model "partly fits" (model_selection.best_context): what works on every word goes on the
        # card, the experts that do not fit wait in RAM.
        in_ram = max(0.0, needed - budget)
        left = free_ram - in_ram
        if left < MOE_RAM_COMFORT_GB or ctx < 16384:
            return {
                "niveau": "limite",
                "texte": _t(
                    "Modèle à experts, juste pour ta machine : {} Go d'experts attendent en mémoire vive et il n'en reste que {} Go de libres. Ferme les gros programmes ; conversation de {} jetons."
                ).format(_gb(in_ram), _gb(max(0.0, left)), ctx),
            }
        return {
            "niveau": "bien",
            "texte": _t(
                "Modèle à experts : ce qui travaille à chaque mot va sur la carte graphique, {} Go d'experts attendent en mémoire vive. Il répond à un bon rythme, mais lit plus lentement les longs messages."
            ).format(_gb(in_ram)),
        }
    if profil.sans_gpu():
        if m["go"] <= 3:
            return {
                "niveau": "bien",
                "texte": _t("Sans carte graphique, un petit modèle comme celui-ci répond à un rythme correct."),
            }
        # On a CPU, the speed follows the share of the model that works on every word.
        active_gb = m["go"] * (full.get("actifs_b") or 0) / full["params_b"] if full.get("params_b") else 0
        if 0 < active_gb <= 1.5:
            return {
                "niveau": "bien",
                "texte": _t(
                    "Modèle à experts : seule une petite partie travaille à chaque mot, il répond à un rythme correct même sans carte graphique."
                ),
            }
        return {
            "niveau": "limite",
            "texte": _t("Sans carte graphique ce modèle tourne sur le processeur : il répond lentement."),
        }
    if ctx < 16384:
        return {
            "niveau": "limite",
            "texte": _t("Tient à peine : la mémoire ne laisse que {} jetons de conversation.").format(ctx),
        }
    if needed <= budget * 0.6:
        return {
            "niveau": "ideal",
            "texte": _t("Très à l'aise sur ta machine : de la marge pour une longue conversation."),
        }
    return {
        "niveau": "bien",
        "texte": _t("Convient à ta machine ({} Go sur {} utilisables).").format(_gb(needed), _gb(budget)),
    }


# What the desktop and the other programs keep on the graphics card.
CARD_RESERVE_GB = 1.0


def judge_card_only(go, profil, ctx, kv_mo_1k=None):
    """The verdict for an engine that NEVER spills into RAM and reserves the conversation window's cache at once.

    ExLlamaV3: TabbyAPI reserves `cache_size`, compressed to Q8. The common judgement said "Juste" of a model that only
    fits by spilling over: once loaded, it failed with "Insufficient VRAM in split for model and cache" (seen on a
    24 GB card, 2026-11-21). Here: weights + cache of `ctx` tokens + margin, on the card alone.
    `kv_mo_1k`: the model's conversation memory read in its config.json (lutin.kv_cache); without it, the cautious
    estimate DEFAULT_KV_MB_PER_1K.
    """
    known = {"kv_mo_1k": kv_mo_1k} if kv_mo_1k else {}
    gpu = profil.gpu_principal() if profil is not None else None
    if not go or gpu is None or not gpu.vram_go:
        return judge(dict({"go": go}, **known), profil, experts_en_ram=False) if profil is not None and go else None
    needed = model_selection.required_memory_gb(
        dict(pseudo_model({"go": go}), go=go, **known), max(4096, int(ctx or 0))
    )
    usable = gpu.vram_go - CARD_RESERVE_GB
    if needed > usable:
        return {
            "niveau": "trop_gros",
            "texte": _t(
                "Ne tient pas avec ce moteur : tout doit tenir dans la carte graphique, environ {} Go avec {} jetons de conversation, et ta carte en a {} d'utilisables. Prends une quantification plus légère (moins de bpw) ou réduis la fenêtre de contexte (Réglages › Général › Réponses)."
            ).format(round(needed, 1), int(ctx), round(usable, 1)),
        }
    if needed > usable * 0.9:
        return {
            "niveau": "limite",
            "texte": _t(
                "Tient dans la carte graphique, sans marge : environ {} Go avec {} jetons de conversation, sur {} d'utilisables. Ferme les autres programmes qui utilisent la carte."
            ).format(round(needed, 1), int(ctx), round(usable, 1)),
        }
    if needed <= usable * 0.6:
        return {
            "niveau": "ideal",
            "texte": _t(
                "Très à l'aise sur ta carte graphique : environ {} Go avec {} jetons de conversation, sur {} d'utilisables."
            ).format(round(needed, 1), int(ctx), round(usable, 1)),
        }
    return {
        "niveau": "bien",
        "texte": _t(
            "Tient dans ta carte graphique : environ {} Go avec {} jetons de conversation, sur {} d'utilisables."
        ).format(round(needed, 1), int(ctx), round(usable, 1)),
    }


def ready_profile(detecter=None):
    """The machine profile if already known; otherwise None, and detection starts in the background.

    The page shows it at the next refresh.
    """
    with _lock:
        fresh = _state["profil"] is not None and time.time() - _state["quand"] < PROFILE_TTL_S
        if fresh or _state["en_cours"]:
            return _state["profil"]
        _state["en_cours"] = True

    def work():
        try:
            if detecter is None:
                from .hardware import detect as detect_machine
            else:
                detect_machine = detecter
            profile = detect_machine()
            with _lock:
                _state["profil"], _state["quand"] = profile, time.time()
        except Exception:  # noqa: BLE001 — an unreadable machine must not break the page
            pass
        finally:
            with _lock:
                _state["en_cours"] = False

    threading.Thread(target=work, daemon=True, name="detection-machine").start()
    return _state["profil"]


def known_profile():
    """The machine profile if it was read, else None: nothing is started. For what only keeps a setting in step, which must not
    run the detection by itself."""
    with _lock:
        return _state["profil"]


def awaited_profile(timeout=25, detecter=None):
    """Like ready_profile, but wait for detection to finish (at most `delai` seconds).

    For a choice that depends on it and cannot be redone (which program to download: CUDA, Vulkan or CPU). Returns None
    if detection fails or exceeds the delay.
    """
    deadline = time.time() + timeout
    profile = ready_profile(detecter)
    while profile is None and time.time() < deadline:
        time.sleep(0.2)
        profile = ready_profile(detecter)
    return profile


def for_list(modeles, profil, catalogue):
    """{identifier: {niveau, texte}} for the Models tab list (empty until the machine is detected).

    `catalogue`: the full models (context memory, maximum size...).
    """
    if profil is None:
        return {}
    known = {c["id"]: c for c in catalogue}
    return {
        m["id"]: judge(
            dict(
                m,
                **{
                    k: v
                    for k, v in known.get(m["id"], {}).items()
                    if k in ("kv_mo_1k", "ctx_max", "params_b", "actifs_b")
                },
            ),
            profil,
        )
        for m in modeles
    }


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _state, initial=True)
