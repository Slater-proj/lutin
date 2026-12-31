"""The model-fit assistant (3.0, E.3, ADR 0056): the planner (`placement`) at work on this machine and this engine.

It keeps the facts of the machine (`machine_probe`, asked in the background: it runs programs), reads the facts of a
model where they are (its file here, the header alone of a remote file, or what the catalogue says of it), applies what
the person leaves to the rest of the PC, and gives three things:

- `verdict`: the short answer of the lists, in the shape of `model_fit.judge` (`{niveau, texte}`) with where the model
  goes;
- `full_plan`: everything the screen of one model shows;
- `launch_plan`: what the start of llama.cpp needs to put the model where the plan said.
"""

import io
import os
import re
import shutil
import threading
import time
import urllib.parse
from pathlib import Path

from . import (
    app_context as _context,
    engine_capabilities,
    engines,
    gguf_model,
    gguf_parts,
    hardware,
    low_end_mode,
    machine_probe,
    measured_speed,
    model_fit,
    offline,
    placement,
    placement_texts,
    storage,
    updates,
)
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

GB = 1_000_000_000  # the catalogues and the sites write decimal gigabytes
GIB = 1 << 30
# The free memory and the free space move: asked again after this many seconds. The rest is read once by the probe.
FACTS_TTL_S = 60
REMOTE_TTL_S = 3600
# The start of a remote file: most headers end before 16 MB (the words of the tokenizer), the largest before 64.
REMOTE_STEPS = (2 << 20, 16 << 20, 64 << 20)
# The room left on the card when a model starts: never less than the first, nor than the second when the person keeps more.
MARGIN_LEAST, MARGIN_FLOOR = 128 << 20, 512 << 20
LEVELS = {"great": "ideal", "good": "bien", "tight": "limite", "blocked": "trop_gros"}
SETTINGS = {"vram": "reserve_vram_go", "ram": "reserve_ram_go", "disk": "reserve_disque_go"}
# The engines that read a GGUF file through the system's cache: what fits nowhere else can stay on the disk.
READS_FROM_DISK = (engines.LLAMACPP, engines.OLLAMA)

_state = {"facts": None, "when": 0.0, "running": False, "tried": False}
_files = {}  # path -> ((time, size), facts of the model)
_remote = {}  # address -> (when, facts of the model)
_lock = threading.Lock()

_ACTIVE = re.compile(r"(\d+(?:\.\d+)?)b[-_ ]?a(\d+(?:\.\d+)?)b", re.IGNORECASE)


# ---------------------------------------------------------------- the machine


def models_folder(engine=None):
    """The folder where the models of this engine go (the one of Ollama when the engine keeps its own)."""
    folder = getattr(engine, "models_folder", None)
    try:
        found = folder() if callable(folder) else None
    except (OSError, ValueError):
        found = None
    if found:
        return Path(found)
    from . import locations

    return Path(os.environ.get("OLLAMA_MODELS") or locations.read_models_config() or Path.home() / ".ollama" / "models")


def _probe(profile, folder):
    try:
        facts = machine_probe.probe(folder, profile)
        with _lock:
            _state.update(facts=facts, when=time.time())
    except Exception:  # noqa: BLE001 — a machine that cannot be probed is judged on its profile
        pass
    finally:
        with _lock:
            _state["running"], _state["tried"] = False, True


def machine(profile=None, folder=None):
    """The facts of this machine, or None while its profile is being read.

    The first answers come from the profile alone (careful speeds); those of the probe follow a few seconds later."""
    profile = profile or model_fit.ready_profile()
    if profile is None:
        return None
    if os.environ.get("LUTIN_TESTS") and not os.environ.get("LUTIN_DEMO"):
        return machine_probe.from_profile(profile, folder)  # the tests ask nothing of the machine that runs them
    with _lock:
        facts, fresh = _state["facts"], time.time() - _state["when"] < FACTS_TTL_S
        start = not fresh and not _state["running"]
        if start:
            _state["running"] = True
    if start:
        folder = folder or models_folder()
        threading.Thread(target=_probe, args=(profile, folder), daemon=True, name="machine-probe").start()
    return facts or machine_probe.from_profile(profile, folder)


def settled():
    """Were the real figures of this machine read (or found unreadable)? A choice that downloads gigabytes waits for them: the
    careful speeds of the first seconds may pick another model."""
    if os.environ.get("LUTIN_TESTS") and not os.environ.get("LUTIN_DEMO"):
        return True
    machine()  # starts the reading when nothing did
    with _lock:
        return _state["facts"] is not None or bool(_state["tried"])


def refresh():
    """The next answer asks the machine again (a folder moved, a disk measured)."""
    with _lock:
        _state["when"] = 0.0


def use():
    """What the person does on the PC while the model runs; "" while they have not said."""
    return str(_m.settings().get("usage_pc") or "")


def chosen_reserve():
    """{"vram", "ram", "disk"}: the bytes the person set themselves (none: the use decides)."""
    settings, chosen = _m.settings(), {}
    for name, key in SETTINGS.items():
        value = settings.get(key)
        if isinstance(value, (int, float)) and value >= 0:
            chosen[name] = round(value * GIB)
    return chosen


def reserve(facts):
    """The bytes left to the rest of the PC: `machine_probe.reserve` with the settings of the person."""
    return machine_probe.reserve(facts, use() or machine_probe.DEFAULT_USE, chosen_reserve())


# ---------------------------------------------------------------- the model


def share_in_name(name):
    """(parameters, those at work) in billions when the name says both (« 35B-A3B »), None otherwise."""
    named = _ACTIVE.search(name)
    return (float(named.group(1)), float(named.group(2))) if named else None


def from_catalogue(size, entry=None, name=""):
    """Facts for a model known by its size only, helped by the catalogue of Lutin or by its name (« 35B-A3B »)."""
    entry = entry or {}
    parameters, active = entry.get("params_b") or 0, entry.get("actifs_b") or 0
    if not parameters:
        parameters, active = share_in_name(name) or (1, 1)
    per_thousand = entry.get("kv_mo_1k") or model_fit.DEFAULT_KV_MB_PER_1K
    known = _nearest_precision(entry, size)
    return placement.sketch(
        size,
        layers=entry.get("couches") or 40,
        lazy=round(known.get("table_go", 0) * GB),
        core=round(known.get("coeur_go", 0) * GB),
        experts=tuple(entry.get("experts") or ()),
        active_share=active / parameters if parameters else 1.0,
        cache_per_token=round(per_thousand * (1 << 20) / 1000),
        context=entry.get("ctx_max") or 131072,
    )


def _nearest_precision(entry, size):
    """The precision of the catalogue whose size is the nearest to `size`, {} when the entry has none: its table and its
    core are those of the file, or close to them."""
    listed = entry.get("precisions") or []
    return min(listed, key=lambda one: abs(one["go"] * GB - size), default={})


def catalogue_entry(ref):
    """What the catalogue says of this model, or of the model of which it is one precision (« qwen3:8b-q8_0 »), or of the
    model this repository publishes."""
    known = [
        model
        for model in _m._CATALOGUE["modeles"]
        if ref in (model["id"], model.get("depot")) or ref.startswith(model["id"] + "-")
    ]
    return max(known, key=lambda model: len(model["id"]), default=None)


def entry_of_installed(name):
    """What the catalogue says of a model that is here: by its name, or by the file it was downloaded as (the engine then
    names it after the file, « Qwen4-35B-A3B-UD-Q4_K_XL », which no entry of the catalogue is called)."""
    from .llamacpp_engine.model_files import installed_name

    return catalogue_entry(name) or next(
        (
            model
            for model in _m._CATALOGUE["modeles"]
            if any(installed_name(one["fichier"]) == name for one in model.get("precisions") or ())
        ),
        None,
    )


def of_file(path):
    """The facts read in the header of this file, {} when it is not a GGUF; read again only when the file changes."""
    try:
        stat = os.stat(path)
    except (OSError, ValueError):
        return {}
    stamp = (stat.st_mtime_ns, stat.st_size)
    with _lock:
        kept = _files.get(str(path))
    if kept and kept[0] == stamp:
        return kept[1]
    facts = gguf_model.read(path)
    with _lock:
        _files[str(path)] = (stamp, facts)
    return facts


def file_of(engine, name):
    """The GGUF file of an installed model, or None (another format, an engine on another machine)."""
    locate = getattr(engine, "_model_file", None)
    if callable(locate):
        try:
            return Path(locate(name))
        except ValueError:
            return None
    if engine.id == engines.OLLAMA and not engines.CONTEXT["en_docker"]():
        from . import ollama_shared_models

        shared = ollama_shared_models.read_shared(engines.CONTEXT["dossier_ollama"]())
        found = shared.get(name) or shared.get(f"{name}:latest")
        return Path(found["fichier"]) if found else None
    return None


def addresses(engine, ref, revision, http=updates.http_get):
    """The addresses of the GGUF files a download would take, in order; none when they are not known."""
    if "/" in ref and ":" not in ref:
        if not revision.lower().endswith(".gguf"):
            return []
        base = f"https://huggingface.co/{urllib.parse.quote(ref)}/resolve/main/"
        return [base + urllib.parse.quote(file) for file in gguf_parts.files_of(revision)]
    if engine.id not in READS_FROM_DISK:
        return []
    from . import ollama_registry, ollama_shared_models

    manifest, _raw = ollama_registry.read_manifest(ref, http)
    space, name, _tag = ollama_registry.decompose(ref)
    digests = [
        str(layer.get("digest") or "")
        for layer in manifest["layers"]
        if isinstance(layer, dict) and layer.get("mediaType") == ollama_shared_models.MODEL_TYPE
    ]
    if not all(ollama_registry.RE_DIGEST.match(digest) for digest in digests):
        return []
    return [ollama_registry.URL.format(espace=space, nom=name, genre="blobs", reference=digest) for digest in digests]


def _head(address, http):
    """(first bytes, whole length) of a remote GGUF file, enough of them for its header to be read; None otherwise."""
    for length in REMOTE_STEPS:
        try:
            status, headers, body = http(address, {"Range": f"bytes=0-{length - 1}"}, 30, taille_max=length)
        except OSError:
            return None
        total = re.search(r"/(\d+)$", str(headers.get("content-range") or ""))
        if status != 206 or not total:
            return None
        body, whole = body[:length], int(total.group(1))
        if gguf_model.readable(io.BytesIO(body), whole) or len(body) >= whole:
            return body, whole
    return None


def of_remote(engine, ref, revision="", http=updates.http_get):
    """The facts read in the headers of a remote model: only the first megabytes of its files are downloaded. {} when
    they cannot be read (no answer, a site that does not serve a part of a file, another format)."""
    offline.require_online(_t("vérifier un modèle avant de le télécharger"))
    from .ollama_registry import RegistryError

    try:
        found = addresses(engine, ref, revision, http)
    except RegistryError:
        return {}
    if not found:
        return {}
    with _lock:
        kept = _remote.get(found[0])
    if kept and time.time() - kept[0] < REMOTE_TTL_S:
        return kept[1]
    heads = []
    for address in found:
        head = _head(address, http)
        if head is None:
            return {}
        heads.append((io.BytesIO(head[0]), head[1]))
    facts = gguf_model.parse_all(heads)
    if facts:
        with _lock:
            _remote[found[0]] = (time.time(), facts)
    return facts


# ---------------------------------------------------------------- the plans


def _options(engine):
    """What this engine can do with a model that does not fit on the card."""
    can = engine_capabilities.of(engine)
    return {
        "experts_in_ram": can.experts_in_ram,
        "from_disk": engine.id in READS_FROM_DISK,
        "expert_cache": bool(getattr(engine, "expert_cache_possible", lambda: False)()),
        "left_free": placement.LEFT_BY_FIT if can.spills_to_cpu else 0,
        **({"cache_type": kind} if (kind := getattr(engine, "cache_type", lambda: None)()) else {}),
    }


def _limit(profile):
    """The memory the person allows a model, in bytes (0: no limit of theirs)."""
    imposed = getattr(profile, "budget_impose", None)
    return round(profile.budget_go() * GIB) if callable(imposed) and imposed() else 0


def _settled(facts):
    """The machine once its programs are closed: the lists judge the machine, not the moment."""
    memory = dict(facts["memory"], free=None, commit_free=None)
    return dict(facts, memory=memory, cards=[dict(card, vram_free=None) for card in facts["cards"]])


def _card_name(on):
    cards = [card for card in on["cards"] if not card["integrated"]]
    return max(cards, key=lambda card: card["vram_total"])["name"] if cards else ""


def _plan(engine, facts, on, profile, **options):
    options.setdefault("context", wanted_window(profile))
    known = {**_options(engine), **measured_speed.correction(engine.id, _card_name(on))}
    return placement.plan(facts, on, reserve(on), limit=_limit(profile), **{**known, **options})


def compact(plan):
    """What a line of a list shows of a plan."""
    parts = ("dense", "conversation", "experts", "vision", "draft", "overhead", "lazy")
    return {
        "level": plan["level"],
        "vram": sum(plan["vram"].get(part, 0) for part in parts),
        "ram": sum(plan["ram"].get(part, 0) for part in parts),
        "disk": sum(plan["disk"].get(part, 0) for part in parts),
        "speed": None if plan["speed"] is None else [round(value, 1) for value in plan["speed"]],
        "context": plan["context"],
        "whole": plan["whole_on_card"],
        "measured": (plan.get("measured") or {}).get("speed"),
        # Not enough room on the disk today: said on the card, never a reason to hide the model.
        "disk_short": next(
            ({"size": note["size"], "free": note["free"]} for note in plan["notes"] if note["code"] == "disk"), None
        ),
        # Blocked by its speed alone: the person may try anyway.
        "insist": [note["code"] for note in plan["notes"] if note["blocks"]] == ["speed"],
    }


def draft_bytes(path, context):
    """The memory of the draft model at `path` beside another one: its weights, and its own copy of a conversation of
    `context` tokens (at 16 bits, what llama.cpp does)."""
    facts = of_file(path)
    if not facts:
        return 0
    return sum(facts["bytes"].values()) + (gguf_model.cache_bytes(facts, context) or 0)


def verdict(engine, size, entry=None, name="", download=True, profile=None, facts=None, **can):
    """{"niveau", "texte", "placement"} of a model of `size` bytes with this engine; None while the machine is not known
    or when the size is not. `download`: it would have to be downloaded first. `can`: what the engine does, when the
    caller knows it better than `engine_capabilities`. `facts`: those of its file, when it was read. A model that is here is
    judged on its own file, or it would no longer get the verdict it was advised with."""
    profile = profile or model_fit.ready_profile()
    on = machine(profile, models_folder(engine)) if profile is not None and size else None
    if on is None:
        return None
    if not facts and not download and name:
        path = file_of(engine, name)
        facts = of_file(path) if path else {}
        entry = entry or entry_of_installed(name)
    facts = facts or from_catalogue(round(size), entry, name)
    plan = _plan(engine, facts, _settled(on), profile, download=round(size) if download else 0, **can)
    if not download:
        plan["measured"] = measured_speed.of_model(engine.id, name or (entry or {}).get("id", ""))
    return {"niveau": LEVELS[plan["level"]], "texte": placement_texts.summary(plan), "placement": compact(plan)}


# Tokens per second beyond which a faster answer changes nothing for the reader: precision is worth more.
FAST_ENOUGH = 30.0


# Below four bits a model loses what made it worth its size; above, one more bit is hard to notice.
FAITHFUL_BITS = 3.75
_BITS = re.compile(
    r"(\d+(?:\.\d+)?)[ _-]?bpw|(?:^|[^a-z0-9])i?q(\d)(?!\d)|(?:^|[^a-z0-9])(?:bf|fp|f)(16|32)(?!\d)", re.I
)


def bits_of(name):
    """The bits per weight a precision says in its name (« UD-Q4_K_XL », « 4.0bpw », « fp16 »), None when it says none."""
    found = _BITS.search(name or "")
    return float(next(group for group in found.groups() if group)) if found else None


def recommend(plans, sizes, names=()):
    """(index, why) of the quantisation to take among `plans` (see `compact`), whose files are of these `sizes`.

    `whole`: the most faithful one that is whole on the card and still fast: at least `FAST_ENOUGH`, or within a quarter
    of the fastest. Compared with the fastest alone, a tiny file no one should take would rule out the good ones; and
    one that is tight (a shortened conversation) comes after those that are not.
    `faithful`: the one above has less than four bits (its `names` say so) and a more faithful one, spread over the
    memories, is at ease and still fast: a model with experts loses little speed there, and much of its worth in two bits.
    `spread`: none is, the most faithful that is at ease and, by the same rule, still fast. `lightest`: tight in every size, the lightest answers best.
    `none`: every one is blocked."""
    order = sorted(range(len(plans)), key=lambda index: sizes[index])

    def middle(index):
        low, high = plans[index]["speed"]
        return (low * high) ** 0.5

    open_ones = [index for index in order if plans[index]["level"] != "blocked"]

    def still_fast(some):
        enough = min(FAST_ENOUGH, 0.75 * max(middle(index) for index in some))
        return [index for index in some if middle(index) >= enough][-1]

    at_ease = [index for index in open_ones if plans[index]["level"] in ("great", "good")]
    whole = [index for index in open_ones if plans[index]["whole"]]
    if whole:
        chosen = still_fast([index for index in whole if plans[index]["level"] != "tight"] or whole)
        bits = [bits_of(name) for name in names] or [None] * len(plans)
        if bits[chosen] is not None and bits[chosen] < FAITHFUL_BITS:
            better = [i for i in at_ease if (bits[i] or 0) >= FAITHFUL_BITS and middle(i) >= FAST_ENOUGH]
            if better:
                return better[-1], "whole" if plans[better[-1]]["whole"] else "faithful"
        return chosen, "whole"
    if at_ease:
        return still_fast(at_ease), "spread"
    if open_ones:
        return open_ones[0], "lightest"
    return None, "none"


def advise(entries):
    """Mark the precision to take among the variants of a model (entries of `model_sources`): `advised`, why it is."""
    judged = [one for one in entries if one["size_gb"] and (one["fit"] or {}).get("placement")]
    index, why = recommend(
        [one["fit"]["placement"] for one in judged],
        [one["size_gb"] for one in judged],
        [one.get("revision") or one.get("name", "") for one in judged],
    )
    for place, one in enumerate(judged):
        one["advised"] = why if place == index else ""
    return entries


def offer(engine, model, profile=None, installed=(), depots=True):
    """How this engine would take a model of the catalogue here: {"id", "revision", "size_gb", "fit", "installed",
    "installed_as"}. `installed_as`: the name it has on this engine once it is here, "" before; a model downloaded from a
    repository is named after its file, and only that name is known to what measures or runs it.

    With `depots`, an engine that takes files of Hugging Face gets the precision that suits the machine; the others, and
    a model without precisions, get its Ollama name."""
    listed = (model.get("precisions") or []) if depots and engine.id == engines.LLAMACPP else []
    if not listed:
        here = model["id"] in installed
        fit = verdict(engine, model["go"] * GB, model, download=not here, profile=profile)
        return {
            "id": model["id"],
            "revision": "",
            "size_gb": model["go"],
            "fit": fit,
            "installed": here,
            "installed_as": model["id"] if here else "",
        }
    from .llamacpp_engine.model_files import installed_name

    here = next((index for index, one in enumerate(listed) if installed_name(one["fichier"]) in installed), None)
    fits = [
        verdict(
            engine, one["go"] * GB, model, name=installed_name(one["fichier"]), download=index != here, profile=profile
        )
        for index, one in enumerate(listed)
    ]
    index = here
    if index is None and all(fits):
        plans, sizes = [fit["placement"] for fit in fits], [one["go"] for one in listed]
        index, _why = recommend(plans, sizes, [one["nom"] for one in listed])
    index = 0 if index is None else index  # every one is blocked: the lightest says what is missing
    chosen = listed[index]
    return {
        "id": model["depot"],
        "revision": chosen["fichier"],
        "size_gb": chosen["go"],
        "fit": fits[index],
        "installed": index == here,
        "installed_as": installed_name(chosen["fichier"]) if index == here else "",
    }


def judged(engine, model, profile, depots=False):
    """What `model_selection.choose` weighs of a model on this machine; None when it is blocked here."""
    offered = offer(engine, model, profile, depots=depots)
    fit = offered["fit"]
    if fit is None or fit["niveau"] == "trop_gros":
        return None
    placed = fit["placement"]
    low, high = placed["speed"]
    return {
        "num_ctx": placed["context"],
        "memoire_go": round((placed["vram"] + placed["ram"]) / GIB, 1),
        "tient": "gpu" if placed["whole"] else "partiel",
        "vitesse": (low * high) ** 0.5,
        "go": offered["size_gb"],
        "juste": fit["niveau"] == "limite",
        "disque": placed["disk_short"] is None,  # there is room for it today
    }


def full_plan(engine, ref, revision="", size=0, installed=False, exact=False, context=0, insist=False, projector=0):
    """Everything the screen shows of one model on this machine; None while the machine is not known.

    `exact`: read the header of the remote file (its first megabytes) instead of working from its size."""
    profile = model_fit.ready_profile()
    on = machine(profile, models_folder(engine)) if profile is not None else None
    if on is None:
        return None
    path = file_of(engine, ref) if installed else None
    facts = of_file(path) if path else {}
    if not facts and exact and not installed:
        facts = of_remote(engine, ref, revision)
    read = bool(facts)
    entry = entry_of_installed(ref) if installed else catalogue_entry(ref)
    if not facts:
        if not size:
            raise ValueError(_t("La taille de ce modèle n'est pas connue : je ne peux pas dire où il irait."))
        facts = from_catalogue(size, entry, f"{ref} {revision}")
    whole = sum(facts["bytes"].values())
    options = {"insist": insist, "projector": projector, "download": 0 if installed else size or whole}
    if context:
        options["context"] = context
    companion = getattr(engine, "draft_bytes", None) if installed else None
    if companion:
        options["draft"] = companion(ref, context or wanted_window(profile))
    busy = engine_loaded(engine)
    plan = _plan(engine, facts, _settled(on) if busy or not installed else on, profile, **options)
    if not busy and not installed:
        # A model to choose is judged on the whole machine; what is open now is only worth a warning.
        now = _plan(engine, facts, on, profile, **options)
        plan["notes"] += [note for note in now["notes"] if note["code"] in ("card_busy", "memory_busy", "commit")]
    plan["measured"] = measured_speed.of_model(engine.id, ref) if installed else None
    if plan["measured"]:
        plan["measured"].update(
            redo=measured_speed.to_redo(engine, ref), slower=measured_speed.slower(engine.id, ref)
        )  # for the open model alone: asking the engine its version for each line of a list would take long
    return {
        "model": {
            "ref": ref,
            "revision": revision,
            "installed": installed,
            "size": size or whole,
            "read": read,  # the figures come from the file itself, not from its size
            "architecture": facts.get("architecture", ""),
            "mixture": bool(facts["bytes"]["experts"]),
            "experts": facts["experts"],
            "experts_used": facts["experts_used"],
            "layers": facts["layers"] if read else 0,
            "context_max": facts["context"],
            "types": sorted(facts.get("types", {}), key=lambda name: -facts["types"][name])[:3],
        },
        "plan": dict(plan, notes=placement_texts.told(plan), summary=placement_texts.summary(plan)),
        "machine": {
            "cards": [card["name"] for card in on["cards"] if not card["integrated"]],
            "disk": {"kind": on["disk"]["kind"], "read_speed": on["disk"]["read_speed"]},
            "unified": on["unified"],
        },
        "use": use(),
    }


def plan_of_installed(engine, name, context, conversations=1):
    """The plan of a model that is here as its bytes alone predict it, without what was measured; None when it cannot be
    made. It is what a measure is compared with, and what says how many `conversations` the machine holds at once."""
    profile = model_fit.ready_profile()
    on = machine(profile, models_folder(engine)) if profile is not None else None
    if on is None:
        return None
    path = file_of(engine, name)
    facts = of_file(path) if path else {}
    if not facts:
        entry = entry_of_installed(name)
        size = (engine.models().get("tailles") or {}).get(name) or (entry["go"] * GB if entry else 0)
        if not size:
            return None
        facts = from_catalogue(size, entry, name)
    uncorrected = {"calibration": 1.0, "calibration_spread": 1.0, "conversations": conversations}
    return _plan(engine, facts, _settled(on), profile, context=context, insist=True, **uncorrected)


def wanted_window(profile):
    """The length of conversation a model is planned for: the one the person typed, else the usual one, shorter without a
    graphics card (`low_end_mode`). Never the one worked out for another model, or a big one was judged on a small one's."""
    r = _m.settings()
    if not r.get("fenetre_auto"):
        return int(r.get("num_ctx") or placement.WANTED_CONTEXT)
    usual = _m.DEFAULT_SETTINGS["num_ctx"]
    return min(usual, low_end_mode.SMALL_MACHINE_CTX) if profile.sans_gpu() else usual


def accepted_window(engine, name):
    """The size the person accepted for this model alone, or 0."""
    return int(_m.settings()["fenetres_par_modele"].get(storage.window_key(engine.id, name)) or 0)


def window_of(engine, name):
    """The window that suits this model on this machine, 0 while the machine is not known."""
    if accepted := accepted_window(engine, name):
        return accepted
    if getattr(engine, "online", False):
        return _m.DEFAULT_SETTINGS["num_ctx"]  # nothing of it is held here
    profile = model_fit.known_profile()  # a setting that is kept starts no detection: the next turn catches up
    if profile is None or machine(profile, models_folder(engine)) is None:
        return 0
    usual = wanted_window(profile)
    plan = plan_of_installed(engine, name, usual)
    return plan["context"] if plan else usual


ROOMIER = (65536, 49152, 32768)  # the windows tried for something long to write, the largest first
SLOWER_AT_MOST = 0.9  # of the usual speed


def roomier_window(engine, name, context):
    """The largest window this model may have here without leaving its place: `context` when none is, or nothing is known.

    A larger one that would push a part of the model off the card, or slow it down, is worth less than it costs."""
    usual = plan_of_installed(engine, name, context)
    if not usual or not usual["speed"]:
        return context
    longest = ROOMIER[-1] if model_fit.ready_profile().sans_gpu() else ROOMIER[0]  # a processor reads slowly
    for wanted in ROOMIER:
        if wanted <= context:
            break
        if wanted > longest:
            continue
        plan = plan_of_installed(engine, name, wanted)
        if (
            plan
            and plan["speed"]
            and plan["context"] == wanted
            and (plan["whole_on_card"], plan["level"]) == (usual["whole_on_card"], usual["level"])
            and sum(plan["speed"]) >= SLOWER_AT_MOST * sum(usual["speed"])
        ):
            return wanted
    return context


def engine_loaded(engine):
    """True when this engine holds a model now, or cannot say: the memory it takes would be counted twice."""
    try:
        return not engine.load_is_known() or bool(engine.in_memory(str(_m.settings().get("modele") or "")))
    except Exception:  # noqa: BLE001 — an engine that cannot say is taken as busy
        return True


# What a start leaves to the other programs of what Windows can still promise.
COMMIT_LEFT = 2 * GIB


def memory_now(on):
    """The memory of this machine at this moment: `on` may be a minute old, and a model was unloaded since."""
    if os.environ.get("LUTIN_TESTS"):
        return on["memory"]  # the tests ask nothing of the machine that runs them
    try:
        memory = {**on["memory"], **machine_probe.read_memory(on["system"])}
        if on["system"] == "windows" and memory["commit_free"] is not None:
            drive = shutil.disk_usage(os.environ.get("SYSTEMDRIVE", "C:") + "\\")
            grows = machine_probe.page_file_room(memory["total"], memory["commit_limit"], drive.total, drive.free)
            memory.update(commit_free=memory["commit_free"] + grows, commit_limit=memory["commit_limit"] + grows)
        return memory
    except Exception:  # noqa: BLE001 — the figures of a minute ago are better than no start
        return on["memory"]


def short_commit(on=None):
    """Can Windows promise less than its memory holds free? Its page file cannot grow then (a full system disk)."""
    on = on or machine()
    if not on:
        return False
    memory = memory_now(on)
    left, limit = memory["commit_free"], memory["commit_limit"]
    if left is None or limit is None:
        return False
    return limit < 1.25 * memory["total"] or left < (memory["free"] or 0)


def stays_on_disk(engine, size):
    """Must a file of `size` bytes be read from the disk as it is needed, because the memory cannot hold it whole? What goes
    to the card counts too: Windows promises as much of its memory for it."""
    profile = model_fit.ready_profile()
    on = machine(profile, models_folder(engine)) if profile is not None else None
    if on is None:
        return False
    memory = memory_now(on)
    if memory["commit_free"] is not None and size > memory["commit_free"] - COMMIT_LEFT:
        return True
    card = sum(card["vram_total"] for card in on["cards"] if not card["integrated"])
    return memory["free"] is not None and size > memory["free"] + card


def _for_now(plan, facts, on, margin):
    """`plan` with what the machine can give at this moment: `margin`, larger when Windows cannot promise as much as the
    card holds, and `mapped`, true when the weights outside the card must stay in their file."""
    memory = memory_now(on)
    cards = [card for card in on["cards"] if not card["integrated"]]
    on_card = sum(
        plan["vram"].get(part, 0) for part in ("dense", "conversation", "experts", "vision", "draft", "overhead")
    )
    # An engine that keeps the experts asked most often on the card holds them all in the memory as well.
    twice = plan["vram"]["experts"] if plan["expert_cache"] and plan["ram"]["experts"] else 0
    outside = twice + sum(
        plan["ram"].get(part, 0) for part in ("dense", "conversation", "experts", "lazy", "draft", "overhead")
    )
    commit, free = memory["commit_free"], memory["free"]
    mapped = bool(plan["disk"]["experts"])
    if commit is not None:
        mapped = mapped or on_card + outside > commit - COMMIT_LEFT
        if cards and mapped:
            # The card may take what is left of the promise, no more.
            total = sum(card["vram_total"] for card in cards)
            margin = max(margin, (total - max(0, commit - COMMIT_LEFT)) // len(cards))
    if free is not None:
        mapped = mapped or outside > free
    return dict(plan, margin=margin, mapped=mapped, mixture=bool(facts["bytes"]["experts"]), layers=facts["layers"])


# On Windows an NVIDIA card does not tell a program what the others hold: it answers « the whole card, less a reserve »
# (llama.cpp #35752: a model eighteen times slower once its pages go back and forth). The reserve is above a gigabyte on
# the cards where it was read; counted low here, so that a little too much room is left rather than too little.
HIDDEN_BY_WINDOWS = 1 << 30


def _through_cuda(engine):
    try:
        return engine.config().get("variante_installee") == "cuda"
    except (AttributeError, OSError, ValueError):
        return False


def taken_now(cards, known):
    """The bytes the open programs hold on the NVIDIA cards at this moment; `known`, a minute old, when they do not say."""
    if os.environ.get("LUTIN_TESTS"):
        return known  # the tests ask nothing of the machine that runs them
    said = machine_probe.parse_nvidia(
        hardware.launch(["nvidia-smi", "--query-gpu=" + machine_probe.NVIDIA_FIELDS, "--format=csv,noheader,nounits"])
    )
    if len(said) != len(cards) or any(card["vram_free"] is None for card in said):
        return known
    return sum(card["vram_total"] - card["vram_free"] for card in said)


def launch_plan(engine, path, context, projector=0, conversations=1, draft=0):
    """The plan for starting the file at `path` now, or None when it cannot be made (the launch is then the usual one).

    With `margin`, the bytes to leave free on the card at that moment: of what the person keeps for the rest of the PC,
    a part is already taken by the programs that are open. `expert_cache`, true when the engine has one; `mapped`, true
    when the weights outside the card are read from the file as they are needed, not copied to the memory first."""
    profile = model_fit.ready_profile()
    on = machine(profile, models_folder(engine)) if profile is not None else None
    facts = of_file(path) if on is not None else {}
    if not facts or facts["kind"] != "model":
        return None
    wanted = {"context": context, "projector": projector, "conversations": conversations, "draft": draft}
    plan = _plan(engine, facts, _settled(on), profile, insist=True, **wanted)
    cards = [card for card in on["cards"] if not card["integrated"]]
    taken = sum(card["vram_total"] - card["vram_free"] for card in cards if card["vram_free"] is not None)
    kept = reserve(on)["vram"]
    margin = max(MARGIN_LEAST, min(kept, MARGIN_FLOOR), kept - taken)
    if on["silent_overflow"] and _through_cuda(engine):
        margin = max(margin, margin + taken_now(cards, taken) - HIDDEN_BY_WINDOWS)
    return _for_now(dict(plan, expert_cache=_options(engine)["expert_cache"]), facts, on, margin)


def measure_disk(engine):
    """Measure the read speed of the disk of the models (about five seconds); bytes per second or None."""
    folder = models_folder(engine)
    speed = machine_probe.measure_disk(folder)
    with _lock:
        if speed and _state["facts"]:
            _state["facts"]["disk"]["read_speed"] = speed
    return speed


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _state, initial=True)
_context.register(__name__, _files, _remote)
