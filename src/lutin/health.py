"""PC health: memory, graphics card, disks; guards before each request; self-test."""

from pathlib import Path
from . import engine_memory
from . import failures
from . import gate
from . import offline
from . import i18n
from .i18n import counted
from .i18n import t as _t
from .i18n import translate
import ctypes
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from . import app_context as _context
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy


# --------------------------------------------------------------------------- PC health: memory, graphics card, disks; guards; self-test


# room to keep on top of the model (context cache, display)
VRAM_MARGIN = int(1.5 * 1024**3)


GB = 1024**3


# folder -> (time, bytes): measuring a big folder is costly, so it is done at most once a minute
SIZE_CACHE = {}
# measure -> (time, value, function): see memo()
MEMO = {}
# folders being measured again in the background
REFRESHED = set()
# seconds: short enough to stay right, long enough that a burst of requests does not measure again each time
MEMO_TTL_S = {
    "vram": 4,
    "comfy": 4,
    "disques": 30,
    "jauge": 10,
}


def memo(key, func):
    """The result of func() kept for a few seconds (MEMO_TTL_S). A measure is costly (nvidia-smi starts a program,
    ComfyUI and network disks can take time to answer) and the guard asks for several before EACH message.
    When the function has been replaced (tests), the kept measure is ignored."""
    now = time.monotonic()
    kept = MEMO.get(key)
    if kept and kept[2] is func and now - kept[0] < MEMO_TTL_S[key]:
        return kept[1]
    value = func()
    MEMO[key] = (now, value, func)
    return value


def forget_measures(*keys):
    """Forgets the kept measures of these keys (all of them when none is given)."""
    for c in keys or list(MEMO):
        MEMO.pop(c, None)


def system_memory():
    """Memory of the PC: total and free RAM, and free "commit" (RAM + swap file: when it is used up, Windows closes
    programs). None when unknown."""
    # documentation screenshots: a fictitious machine
    if os.environ.get("LUTIN_DEMO"):
        return {"total": 32 * 1024**3, "libre": 17 * 1024**3, "engagement_libre": 40 * 1024**3}
    try:
        if os.name == "nt":

            class MemoryState(ctypes.Structure):
                _fields_ = [
                    ("longueur", ctypes.c_ulong),
                    ("charge", ctypes.c_ulong),
                    ("total", ctypes.c_ulonglong),
                    ("libre", ctypes.c_ulonglong),
                    ("echange_total", ctypes.c_ulonglong),
                    ("echange_libre", ctypes.c_ulonglong),
                    ("virtuel_total", ctypes.c_ulonglong),
                    ("virtuel_libre", ctypes.c_ulonglong),
                    ("etendu_libre", ctypes.c_ulonglong),
                ]

            e = MemoryState()
            e.longueur = ctypes.sizeof(e)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(e)):
                return {"total": e.total, "libre": e.libre, "engagement_libre": e.echange_libre}
            return None
        values = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, _, rest = line.partition(":")
            values[key] = int(rest.split()[0]) * 1024
        return {
            "total": values["MemTotal"],
            "libre": values.get("MemAvailable", values["MemFree"]),
            "engagement_libre": values.get("MemAvailable", values["MemFree"]) + values.get("SwapFree", 0),
        }
    except (OSError, KeyError, ValueError, AttributeError):
        return None


def video_memory():
    """Memory of the NVIDIA graphics card (through nvidia-smi). None when absent or silent."""
    if os.environ.get("LUTIN_DEMO"):
        return {
            "nom": "NVIDIA GeForce RTX 4070",
            "total": 12 * 1024**3,
            "utilise": 5600 * 1024**2,
            "libre": 12 * 1024**3 - 5600 * 1024**2,
        }
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        r = subprocess.run(
            [exe, "--query-gpu=name,memory.total,memory.used,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            timeout=6,
        )
        name, total, used, free = [
            p.strip() for p in r.stdout.decode("utf-8", "replace").strip().splitlines()[0].split(",")
        ][:4]
        return {
            "nom": name,
            "total": int(float(total)) * 1024**2,
            "utilise": int(float(used)) * 1024**2,
            "libre": int(float(free)) * 1024**2,
        }
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def disk_space(path):
    """Free space of the disk holding this path (or of the nearest existing folder). None when unreachable (NAS switched
    off...)."""
    p = Path(path)
    for _ in range(6):
        try:
            if p.exists():
                u = shutil.disk_usage(str(p))
                return {"total": u.total, "libre": u.free, "racine": str(p.anchor or p)}
        except OSError:
            return None
        p = p.parent
    return None


def measure_folder(key, timeout):
    """Total size in bytes of a folder, walked for at most `delai` seconds; the size is cached."""
    total, limit = 0, time.time() + timeout
    for root, _, names in os.walk(key):
        for n in names:
            try:
                total += os.path.getsize(os.path.join(root, n))
            except OSError:
                pass
        if time.time() > limit:
            break
    SIZE_CACHE[key] = (time.time(), total)
    return total


def folder_size(d, timeout=4.0):
    """Size of a folder in bytes (a walk of a few seconds at most). A measure older than a minute is returned as it is and
    measured again in the background: walking a big data folder (or a network share) never delays an answer. Only the very
    first measure is done on the spot."""
    key = str(d)
    cached = SIZE_CACHE.get(key)
    if cached is None:
        return measure_folder(key, timeout)
    if time.time() - cached[0] >= 60 and key not in REFRESHED:
        REFRESHED.add(key)

        def redo():
            try:
                measure_folder(key, timeout)
            finally:
                REFRESHED.discard(key)

        threading.Thread(target=redo, daemon=True).start()
    return cached[1]


def ollama_models_folder():
    """The folder where Ollama keeps its models."""
    from . import locations

    return locations.models_folder()


def model_size(name, charge=None):
    """Bytes of video memory the model needs: its size from Ollama (that of the model already loaded if we have it,
    otherwise from the list of installed models), else the size announced in the catalogue."""
    if charge and charge.get("taille"):
        return int(charge["taille"])
    if charge is not None:
        # already loaded by an engine that does not say its size (llama.cpp): nothing more to find. Before, the request
        # asked a second time for the room of the model already there and waited 15 minutes
        return 0
    t = (_m.engine_state().get("tailles") or {}).get(name)
    if t:
        return int(t)
    return int(next((m["go"] for m in _m.MODELS if m["id"] == name), 0) * GB)


def gb(nbytes):
    """Human-readable size, such as "12.3 GB" (or "12,3 Go" in French)."""
    text = f"{nbytes / GB:.1f}"
    return text + " GB" if i18n.language() == "en" else text.replace(".", ",") + " Go"


def threshold_level(free, warn_threshold, critical_threshold):
    """The level of a free amount: "critique" below the critical threshold, "attention" below the warning one, else "ok"."""
    return "critique" if free < critical_threshold else "attention" if free < warn_threshold else "ok"


def assess_health(m, r, model_need=0, charge=None, partial_possible=False):
    """Reads the measures. Each line: id, name, level (ok / attention / critique), value, advice. charge: the state of the
    model in Ollama (ps_modele) or None. partial_possible: the engine splits the layers between the card and the processor
    by itself (llama.cpp), so a model a bit too big is not a blockage."""
    items = []

    def add(item_id, name, level, value, advice="", used=None, total=None):
        item = {"id": item_id, "nom": name, "niveau": level, "valeur": value, "conseil": advice}
        if total:
            # what the gauge of the page draws: bytes used out of bytes (the ceiling, for the data folder)
            item["nombres"] = {"utilise": max(0, int(used or 0)), "total": int(total)}
        items.append(item)

    ram_threshold, disk_threshold = r["seuil_ram_go"] * GB, r["seuil_disque_go"] * GB
    if m.get("ram"):
        free = m["ram"]["libre"]
        n = threshold_level(free, ram_threshold, ram_threshold / 2)
        add(
            "ram",
            "Mémoire vive (RAM)",
            n,
            "{} libres sur {}".format(gb(free), gb(m["ram"]["total"])),
            ""
            if n == "ok"
            else "Ferme des programmes (navigateur, ComfyUI...) avant de continuer : Windows ferme des applications quand la mémoire est épuisée.",
            used=m["ram"]["total"] - free,
            total=m["ram"]["total"],
        )
        commit = m["ram"]["engagement_libre"]
        n = threshold_level(commit, ram_threshold * 2, ram_threshold)
        advice = (
            ""
            if n == "ok"
            else "Risque de plantage de Windows : libère de la mémoire, ou agrandis le fichier d'échange (Paramètres système avancés)."
        )
        if charge is not None and n == "critique":
            # Windows counts the card's memory in the commit (llama-server: 20.8 GB on a 24 GB card, 21.9 GB of commit): the loaded model is most of it
            n, advice = (
                "attention",
                "Le modèle chargé en occupe la plus grande partie (sous Windows, sa place sur la carte graphique y est comptée) : une demande n'en prend pas plus. Pour charger un autre modèle, Lutin déchargera d'abord celui-ci ; agrandir le fichier d'échange laisse plus de marge.",
            )
        add("engagement", "Mémoire + fichier d'échange", n, _t("{} disponibles").format(gb(commit)), advice)
    else:
        add(
            "ram",
            "Mémoire vive (RAM)",
            "attention",
            _t("mesure impossible"),
            "Je ne peux pas lire la mémoire de ce PC.",
        )
    v = m.get("vram")
    if v:
        need = model_need
        if charge and not charge.get("taille"):
            add(
                "vram",
                "Mémoire vidéo ({})".format(v["nom"]),
                "ok",
                _t(
                    "{} libres sur {} ({} déjà pris) ; modèle chargé (sa part sur la carte est dans la liste ci-dessous)"
                ).format(gb(v["libre"]), gb(v["total"]), gb(v["utilise"])),
                used=v["utilise"],
                total=v["total"],
            )
        elif charge:
            partial = charge["taille"] and charge["vram"] < 0.9 * charge["taille"]
            add(
                "vram",
                "Mémoire vidéo ({})".format(v["nom"]),
                "attention" if partial else "ok",
                "{} libres sur {} ; modèle chargé à {} % sur la carte".format(
                    gb(v["libre"]),
                    gb(v["total"]),
                    round(100 * charge["vram"] / charge["taille"]) if charge["taille"] else 0,
                ),
                ""
                if not partial
                else "Une partie du modèle tourne sur le processeur (lent) : ferme ComfyUI ou baisse la fenêtre de contexte."
                if (m.get("comfy") or {}).get("actif")
                else "Ce modèle est plus grand que la carte graphique : une partie tourne sur le processeur, c'est plus lent. Un modèle plus petit répondra plus vite.",
                used=v["utilise"],
                total=v["total"],
            )
        else:
            n = (
                "critique"
                if need and v["libre"] < 0.9 * need
                else "attention"
                if need and v["libre"] < need + VRAM_MARGIN
                else "ok"
            )
            if n == "critique" and partial_possible:
                # llama.cpp puts the rest on the processor: slower, not blocked
                n = "attention"
            # The level does NOT come from how full the card is: it compares the free room with what the CHOSEN model
            # (not loaded yet) needs.
            missing = max(0, need - v["libre"])
            text = _t("{} libres sur {} ({} déjà pris) ; le modèle choisi demande environ {}").format(
                gb(v["libre"]), gb(v["total"]), gb(v["utilise"]), gb(need)
            )
            if n == "ok":
                advice = ""
            elif partial_possible and need > v["total"]:
                # wider than the card by nature: a choice of the person, which freeing room would not change
                n, advice = "ok", _spread_text()
            elif partial_possible:
                advice = _t(
                    "Il manque environ {} pour tout mettre sur la carte : le moteur en laissera une partie sur le processeur (plus lent). Ferme les programmes qui utilisent la carte, ou choisis un modèle plus petit."
                ).format(gb(missing))
            else:
                advice = _t(
                    "Le modèle ne tiendra pas (ou juste) sur la carte, il manque environ {} : ferme les programmes qui l'utilisent (liste ci-dessous), ou clique sur « 🧹 VRAM »."
                ).format(gb(missing))
            add("vram", "Mémoire vidéo ({})".format(v["nom"]), n, text, advice, used=v["utilise"], total=v["total"])
    c = m.get("comfy") or {}
    if c.get("actif"):
        busy = c.get("en_cours", 0) > 0
        add(
            "comfy",
            "ComfyUI",
            "attention" if busy else "ok",
            counted("génère {} image(s), {} en attente").format(c["en_cours"], c["attente"])
            if busy
            else "ouvert, au repos",
            "Il occupe la carte graphique : attends la fin de la génération avant de poser une question lourde."
            if busy
            else "Il garde des modèles en mémoire vidéo : ferme-le si le modèle de langage déborde.",
        )
    for name, d in (m.get("disques") or {}).items():
        item_id = {
            "Ollama (modèles)": "disque-ollama",
            "Projet": "disque-projet",
            "Données de l'assistant": "disque-donnees",
        }.get(name, "disque")
        if d:
            n = threshold_level(d["libre"], disk_threshold, disk_threshold / 2)
            add(
                item_id,
                _t("Disque : {}").format(_t(name)),
                n,
                "{} libres sur {} ({})".format(gb(d["libre"]), gb(d["total"]), d["racine"]),
                "" if n == "ok" else "Fais de la place sur ce disque.",
                used=d["total"] - d["libre"],
                total=d["total"],
            )
        else:
            add(
                item_id,
                _t("Disque : {}").format(_t(name)),
                "attention",
                _t("injoignable"),
                "Le disque ou le partage réseau ne répond pas.",
            )
    ceiling = r["plafond_donnees_go"] * GB
    size = m.get("donnees_octets", 0)
    n = "critique" if size > ceiling * 1.5 else "attention" if size > ceiling else "ok"
    add(
        "donnees",
        "Dossier de données de l'assistant",
        n,
        _t("{} (plafond {})").format(gb(size), gb(ceiling)),
        ""
        if n == "ok"
        else "Les plus anciennes sauvegardes de fichiers sont supprimées automatiquement ; vérifie aussi les conversations.",
        used=size,
        total=ceiling,
    )
    order = {"ok": 0, "attention": 1, "critique": 2}
    return {"niveau": max((i["niveau"] for i in items), key=lambda x: order[x], default="ok"), "items": items}


def _spread_text():
    return _t(
        "Ce modèle est plus grand que la carte graphique : le moteur en laisse une partie sur le processeur. C'est prévu, il répond seulement plus lentement."
    )


def _engine_splits_itself(r):
    """Does the chosen engine split the model between the card and the processor by itself? Yes for Ollama and llama.cpp
    (`--fit`): a model a bit too big then runs more slowly, but it runs.
    An "OpenAI-compatible" server is unknown: nothing is promised."""
    return ((r or {}).get("moteur") or "ollama") in ("ollama", "llamacpp")


def _model_on_another_machine(r):
    """The chosen model exists only on another machine (in the list of choices): neither the card nor the memory of this
    machine has to hold it."""
    try:
        from . import machines

        return machines.remote_model(r, _m.engine_state().get("installes", [])) is not None
    except Exception:  # noqa: BLE001
        return False


def _unload_before_loading(r):
    """Automatic unloading of the models left in memory (and the wait) starts on the "critique" state, so only for an
    engine that can unload: Ollama. With llama.cpp, the server manages the room itself."""
    return ((r or {}).get("moteur") or "ollama") == "ollama"


def _cache_reserve(r, charge):
    """What the chosen engine reserves for the conversation cache when it loads the model and cannot spill (ExLlamaV3); 0 once the model is loaded."""
    if charge is not None:
        return 0
    try:
        return int(_m.local_engine(r).reserved_cache(r.get("modele"), int(r.get("num_ctx") or 0)) or 0)
    except Exception:  # noqa: BLE001  (an estimate: never an error more)
        return 0


def health_state(r=None):
    """The health items for the page: memory, card, disks, and the notices of the conversation database."""
    r = r or _m.settings()
    charge = _m.model_ps(r["modele"])
    need = 0 if _model_on_another_machine(r) else model_size(r["modele"], charge) + _cache_reserve(r, charge)
    state = assess_health(_m.system_measures(), r, need, charge, _engine_splits_itself(r))
    try:
        from . import store

        # network share, unreadable database set aside (ADR 0017)
        notices = store.notices()
    except Exception as error:  # noqa: BLE001  (one health line more: never lose the whole screen)
        _m.log_event(f"Santé : avis de la base impossibles ({error!r}).")
        notices = []
    for level, text in notices:
        state["items"].append(
            {
                "id": "base",
                "nom": _t("Base des conversations"),
                "niveau": "critique" if level == "erreur" else "attention",
                "valeur": text,
                "conseil": "",
            }
        )
    if notices:
        order = {"ok": 0, "attention": 1, "critique": 2}
        state["niveau"] = max((i["niveau"] for i in state["items"]), key=lambda x: order[x])
    return state


# (conversation, health line) -> last level announced: a warning is repeated only when it changes
ALERTS_SEEN = {}


# a request blocked for lack of memory is kept and resumed by itself when the room comes back, for at most this long
RESOURCE_WAIT_S = 900
# seconds between two checks while waiting
WAIT_STEP_S = 5


def _spills_safely(r, need, measures):
    """May an Ollama model that does not fit on the card start all the same? Ollama leaves the rest to the processor, so yes
    when the memory of the PC can take it and keep its margin: slower, but it answers. Not while ComfyUI is generating:
    the card comes back by itself, waiting for it is worth it."""
    video, memory = measures.get("vram"), measures.get("ram")
    if not (_engine_splits_itself(r) and video and memory) or (measures.get("comfy") or {}).get("en_cours", 0) > 0:
        return False
    return need - video["libre"] <= memory["libre"] - r["seuil_ram_go"] * GB


def _blockers(r, emit, conv_id=""):
    """What prevents starting the model right now (list of "critique" health items), after trying to unload the Ollama
    models that occupy the card. Empty: go ahead."""
    if _model_on_another_machine(r):
        # the model runs on another machine: nothing is missing here
        return []
    from .agent.engine import _warn_once  # the agent imports this module back

    engine = (r or {}).get("moteur") or "ollama"
    charge = _m.model_ps(r["modele"])
    need = model_size(r["modele"], charge) + _cache_reserve(r, charge)
    assessment = assess_health(
        _m.system_measures(), r, need, charge, _engine_splits_itself(r) and not _unload_before_loading(r)
    )
    if charge is None and any(
        i["niveau"] == "critique" and i["id"] in ("ram", "engagement", "vram") for i in assessment["items"]
    ):
        # only Ollama's models were unloaded before: a llama.cpp model of 20 GB kept the card while ExLlamaV3 waited for room nothing would give back
        kept_engines = _m.kept_models(sauf=engine)
        if kept_engines:
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "La mémoire est trop pleine pour charger ce modèle : je décharge ce que les moteurs gardent en mémoire ({})."
                    ).format(", ".join(kept_engines)),
                }
            )
            _m.free_vram(tout=True, sauf=engine)
            time.sleep(1.5)
            forget_measures("vram")
            assessment = assess_health(
                _m.system_measures(), r, need, charge, _engine_splits_itself(r) and not _unload_before_loading(r)
            )
    if charge is None and any(i["niveau"] == "critique" and i["id"] == "vram" for i in assessment["items"]):
        # what could be unloaded was: the model is bigger than the room of the card, which waiting would not change
        measures = _m.system_measures()
        if _spills_safely(r, need, measures):
            assessment = assess_health(measures, r, need, charge, True)
    watched = (
        ("ram", "vram", "comfy", "disque-donnees")
        if charge is not None
        else ("ram", "engagement", "vram", "comfy", "disque-donnees")
    )
    video = _m.system_measures().get("vram")
    if charge is None and video and need > video["total"] and _engine_splits_itself(r) and _warn_once(r["modele"]):
        emit({"type": "info", "texte": _spread_text()})  # said once, calmly: nothing is wrong
    for i in assessment["items"]:
        # A model wider than the card stays so: said once per model, not again at the top of every new conversation.
        lasting = i["id"] == "vram" and charge is not None
        seen = ("model " + str(r["modele"]) if lasting else conv_id, i["id"])
        if i["id"] in watched and ALERTS_SEEN.get(seen, "ok") != i["niveau"]:
            ALERTS_SEEN[seen] = i["niveau"]
            # the answer itself says it too, once the model is loaded: whichever comes first is enough
            # a disk that fills up does not change this answer: the page of the PC says it, not the conversation
            if i["niveau"] == "attention" and i["id"] != "disque-donnees" and (not lasting or _warn_once(r["modele"])):
                emit({"type": "info", "texte": "⚠ {} : {}. {}".format(i["nom"], i["valeur"], i["conseil"]).strip()})
    # a model already loaded by its engine asks for no more memory
    blocking = ("ram", "engagement", "vram", "disque-donnees") if charge is None else ("disque-donnees",)
    return [i for i in assessment["items"] if i["niveau"] == "critique" and i["id"] in blocking]


def check_before_request(r, emit, conv_id="", stop=None):
    """Guard: before starting the model, checks that there is enough memory and room. If not, your request is KEPT and
    Lutin waits (15 minutes at most; `stop` interrupts it) for the room to come back, then answers by itself.
    Returns False (and explains why) if the room did not come back: the request could crash the PC."""
    if not _m.RESOURCE_GUARD or not r.get("garde_ressources"):
        return True
    blocking = _blockers(r, emit, conv_id)
    if blocking and stop is not None and not r.get("_mission") and RESOURCE_WAIT_S > 0:
        emit(
            {
                "type": "info",
                "texte": _t(
                    "⏳ Pas assez de mémoire pour l'instant ({}). Ta demande est gardée : je réponds dès que la place revient (jusqu'à {} minutes). Clique sur Arrêter pour annuler."
                ).format(
                    " ; ".join("{} : {}".format(translate(i["nom"]), translate(i["valeur"])) for i in blocking),
                    max(1, round(RESOURCE_WAIT_S / 60)),
                ),
            }
        )
        deadline = time.time() + RESOURCE_WAIT_S
        while blocking and not stop.is_set() and time.time() < deadline:
            stop.wait(WAIT_STEP_S)
            if stop.is_set():
                break
            blocking = _blockers(r, lambda e: None, conv_id)
        if not blocking:
            emit({"type": "info", "texte": _t("✔ La mémoire est revenue : je réponds.")})
            return True
        if stop.is_set():
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "Attente annulée. Ta demande est gardée : écris « continue » quand il y aura de la place."
                    ),
                    "category": failures.CANCEL,
                }
            )
            return False
    if blocking:
        emit(
            {
                "type": "erreur",
                "texte": _t(
                    "Demande suspendue pour protéger le PC :\n{}\nRègle le problème puis écris « continue » (ou décoche « Garde-fous ressources » dans Réglages pour passer outre)."
                ).format(
                    "\n".join(
                        "• {} : {}. {}".format(translate(i["nom"]), translate(i["valeur"]), translate(i["conseil"]))
                        for i in blocking
                    )
                ),
                # the PC lacks memory or disk for the turn: what it needs is not available
                "category": failures.DEPENDENCY,
            }
        )
        _m.log_event(
            "Demande suspendue (ressources) : " + "; ".join("{} {}".format(i["id"], i["valeur"]) for i in blocking)
        )
        return False
    return True


def watch_comfy_once():
    """ComfyUI is generating (or has images waiting) while a model of Ollama or of Lutin's llama.cpp occupies the card: the
    model is unloaded to leave it the room, unless the assistant is answering right now. Returns True when an unload happened. (The model
    reloads by itself at the next question.)"""
    if not _m.settings().get("liberer_si_comfy", True) or _m.ACTIVE_TURNS:
        return False
    c = _m.comfy_state()
    if not (c["actif"] and (c["en_cours"] or c["attente"])):
        return False
    if not engine_memory.llamacpp_runs():
        try:
            if not _m.ollama_json("/api/ps", None, 3).get("models"):
                return False
        except (urllib.error.URLError, OSError, ValueError):
            return False
    _m.free_vram()
    _m.log_event(
        "ComfyUI travaille ({} en cours, {} en attente) : les modèles en mémoire sont déchargés pour lui laisser la carte graphique.".format(
            c["en_cours"], c["attente"]
        )
    )
    return True


def watch_loop():
    """Background loop: measures the data folder once, then watches ComfyUI and the idle models every 3 seconds."""
    try:
        # first measure of the data folder, made here and not during the first request
        folder_size(_m.DATA)
    except Exception as error:  # noqa: BLE001
        _m.log_event(f"Mesure du dossier de données : {error!r}")
    while True:
        try:
            watch_comfy_once()
        except Exception as error:  # noqa: BLE001
            _m.log_event(f"Surveillance de ComfyUI : {error!r}")
        try:
            engine_memory.unload_when_idle()
        except Exception as error:  # noqa: BLE001
            _m.log_event(f"Déchargement d'un modèle inutilisé : {error!r}")
        time.sleep(3)


def git_setup(g):
    """What the page needs to offer git in the work folder, from a `git_state()` that is not available: `{state, folder,
    refusal, platform}`, or None when it is a real error (git refused or failed) and not a choice (no git, not a repository).
    The Health check and Projects › Git both show it."""
    if g.get("code") not in ("no_git", "not_repo"):
        return None
    from . import change_review

    folder = str(_context.root())
    return {
        "state": g["code"],
        "folder": folder,
        "refusal": change_review.git_init_refusal(folder) if g["code"] == "not_repo" else "",
        "platform": {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux"),
    }


class _Information(Exception):
    """What a check says when nothing is wrong but the person should know: shown as information, never as a failure. `extra`
    is a dict of more fields for the page (what it needs to offer an action)."""

    def __init__(self, text, extra=None):
        super().__init__(text)
        self.extra = extra or {}


def run_selftest(profond=False):
    """A series of end-to-end checks. profond=True also gets the real model to answer (it loads it into memory, which can
    take a minute)."""
    r = _m.settings()
    results = []

    def attempt(name, func, important=True):
        start = time.time()
        extra = {}
        try:
            detail = func()
            ok = True
        except _Information as note:
            ok, detail, extra = True, str(note), dict(note.extra, info=True)
        except Exception as e:  # noqa: BLE001
            ok, detail = False, str(e)[:300] or type(e).__name__
        results.append(
            {
                "nom": name,
                "ok": ok,
                "important": important,
                "detail": detail if isinstance(detail, str) else "",
                "duree": round(time.time() - start, 1),
                **extra,
            }
        )

    o = _m.engine_state()
    # The chosen engine (or the lent machine), the one a conversation talks to: the check names it and asks it.
    engine = _m.current_engine(r)

    def engine_answers():
        if not o["actif"]:
            if engine.id != "ollama":
                raise RuntimeError(_t("Le moteur « {} » ne répond pas (Modèles › Moteurs).").format(engine.name))
            raise RuntimeError(_t("Ollama ne répond pas sur {} (bouton « Démarrer Ollama »).").format(_m.OLLAMA))
        return _t("{} modèle(s) installé(s)").format(len(o["installes"]))

    def model_present():
        if r["modele"] not in o["installes"]:
            raise RuntimeError(_t("Le modèle actif « {} » n'est pas installé (onglet Modèles).").format(r["modele"]))
        caps = _m.capabilities(r["modele"])
        if caps is None:
            return _t("{} installé").format(r["modele"])
        return _t("{} installé ; capacités : {}").format(r["modele"], ", ".join(sorted(caps)))

    def write_data():
        f = _m.DATA / ("autotest-" + secrets.token_hex(3) + ".tmp")
        try:
            _m.write_atomic(f, "essai éàü ✓")
            if f.read_text(encoding="utf-8") != "essai éàü ✓":
                raise RuntimeError(_t("Le fichier relu est différent de celui écrit."))
        finally:
            f.unlink(missing_ok=True)
        return _t("écriture, relecture et suppression dans donnees/")

    def conversations_ok():
        c = _m.conv_new()
        try:
            c["messages"].append({"role": "user", "content": "test"})
            _m.conv_write(c)
            if _m.conv_read(c["id"])["messages"][0]["content"] != "test":
                raise RuntimeError(_t("La conversation relue est différente."))
        finally:
            _m.conv_delete(c["id"])
        return _t("création, enregistrement, lecture")

    def file_tools():
        f = _context.root() / ".autotest-assistant.tmp"
        try:
            f.write_text("a\nb\n", encoding="utf-8")
            text, _eol = _m.read_exact(f)
            new, _ = _m.replace_once(text, "b", "c")
            if new != "a\nc\n":
                raise RuntimeError(_t("Le remplacement de texte ne fonctionne pas."))
        finally:
            f.unlink(missing_ok=True)
        return _t("lecture et remplacement de texte dans le projet")

    def plan_and_recall():
        _m.PLAN["sections"] = _m.build_plan()
        _m.recall_tool("assistant", 1)
        return _t("plan du projet : {} dossier(s) ; recherche dans les documents prête").format(
            len(_m.PLAN["sections"])
        )

    def git_ok():
        g = _m.git_state()
        if not g["dispo"]:
            if g.get("code") in ("no_git", "not_repo"):
                # not a failure: git is optional, and a work folder is followed only when the person wants it
                raise _Information(
                    _t("Ce dossier de travail n'est pas suivi par git (facultatif).")
                    if g["code"] == "not_repo"
                    else _t("git n'est pas installé sur cette machine (facultatif)."),
                    {"git": git_setup(g)},
                )
            raise RuntimeError(g["raison"])
        return _t("branche {}, {} changement(s) en attente").format(g["branche"], g["total"])

    def web_ok():
        if offline.is_active():
            return _t("désactivé (mode hors ligne strict)")
        if not r.get("web", True):
            return _t("désactivé dans les options")
        text = _m.tool_web_search("assistant local test", 1, {"web": True})
        if "Aucun résultat" in text:
            raise RuntimeError(_t("DuckDuckGo n'a rien renvoyé (limitation temporaire, ou pas d'internet)."))
        return _t("recherche web fonctionnelle")

    def other_tools():
        t = []
        for name, url in (
            (_t("outil d'images"), _m.TOOL_URL + "/api/sante"),
            ("ComfyUI", os.environ.get("COMFY_URL", "http://127.0.0.1:8188")),
        ):
            try:
                urllib.request.urlopen(url, timeout=1.5).close()
                t.append(_t("{} : répond").format(name))
            except (urllib.error.URLError, OSError, ValueError):
                t.append(_t("{} : éteint (normal s'il n'est pas lancé)").format(name))
        return " ; ".join(t)

    def resources():
        s = health_state(r)
        bad = [i for i in s["items"] if i["niveau"] != "ok"]
        if s["niveau"] == "critique":
            raise RuntimeError(
                "; ".join(
                    "{} : {}".format(translate(i["nom"]), translate(i["valeur"]))
                    for i in bad
                    if i["niveau"] == "critique"
                )
            )
        if not bad:
            return _t("tout est en ordre")
        return _t("à surveiller : {}").format(
            "; ".join("{} ({})".format(translate(i["nom"]), translate(i["valeur"])) for i in bad)
        )

    def generation():
        body = {
            "model": r["modele"],
            "messages": [{"role": "user", "content": "Réponds uniquement par le mot OK."}],
            "stream": False,
            "think": False,
            "options": _m.model_options(r, 0, num_predict=12),
        }
        reply = gate.chat(engine, body, 240, gate.CHECKING)
        if not (reply.get("message", {}).get("content") or "").strip():
            raise RuntimeError(_t("Le modèle n'a rien répondu."))
        v = _m.compute_speed(dict(reply, eval_count=max(int(reply.get("eval_count") or 0), 5)))
        if not v:
            return _t("réponse reçue")
        return _t("réponse reçue ({} jetons/s, chargement {} s)").format(v["ecriture"], v["chargement"])

    attempt(_t("{} répond").format(engine.name), engine_answers)
    attempt(_t("Modèle actif installé"), model_present)
    attempt(_t("Écriture dans les données"), write_data)
    attempt("Conversations", conversations_ok)
    attempt(_t("Lecture et modification de fichiers"), file_tools)
    attempt(_t("Plan du projet et recherche"), plan_and_recall)
    attempt(_t("Mémoire, carte graphique, disques"), resources)
    attempt("Git", git_ok, important=False)
    attempt(_t("Recherche web"), web_ok, important=False)
    attempt(_t("Outil d'images et ComfyUI"), other_tools, important=False)
    if profond:
        attempt(_t("Le modèle répond vraiment"), generation)
    return {"ok": all(x["ok"] for x in results if x["important"]), "resultats": results, "profond": bool(profond)}


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, ALERTS_SEEN, MEMO, REFRESHED, SIZE_CACHE)
