"""The command line of llama-server.

The router's preset file, the options this llama-server knows (read from its help) and the options adapted to the
machine (threads, memory cache, --fit).
"""

import os
import subprocess
from pathlib import Path

from .common import EMBEDDING_WORDS, RE_PRESET_NAME
from .. import app_context as _context


def is_embedding(nom):
    """Tell whether this model embeds text (search by meaning) instead of chatting, judging by its name."""
    lowered = str(nom).lower()
    return any(word in lowered for word in EMBEDDING_WORDS)


def preset_text(modeles, ctx, settings):
    """Return the preset file of the router mode (llama-server INI format).

    One section per model, with its file, its image projector if any, and its settings. `modeles` is
    [(name, file, projector or None)]; `reglages` is {fils, n_cpu_moe, ngl, ...}, and `par_modele` the options of one
    model alone: {name: [(option, value)]}.
    """
    lines = ["version = 1", "", "[*]", f"c = {int(ctx)}"]
    if settings.get("fils"):
        lines.append("threads = {}".format(int(settings["fils"])))
    if settings.get("n_cpu_moe"):
        lines.append("n-cpu-moe = {}".format(int(settings["n_cpu_moe"])))
    if settings.get("ngl"):
        lines.append("n-gpu-layers = {}".format(int(settings["ngl"])))
    if settings.get("sans_mmap"):
        lines.append("no-mmap = true")
    elif settings.get("chargement_direct"):
        # llama.cpp 1.0: `no-mmap` no longer exists.
        lines.append("load-mode = none")
    if settings.get("cache_ram") is not None:
        lines.append("cache-ram = {}".format(int(settings["cache_ram"])))
    if settings.get("cache_8_bits"):
        lines += ["flash-attn = on", "cache-type-k = q8_0", "cache-type-v = q8_0"]
    lines += [f"{name} = {value}" for name, value in settings.get("cache", [])]
    for name, model_file, projector in modeles:
        if not RE_PRESET_NAME.match(str(name)):
            continue
        own = settings.get("par_modele", {}).get(name, [])
        lines += ["", f"[{name}]", "model = {}".format(str(model_file).replace("\\", "/"))]
        if projector:
            lines.append("mmproj = {}".format(str(projector).replace("\\", "/")))
        if is_embedding(name):
            lines.append("embeddings = true")
        # In the file an option has its long name without the dashes, and a flag is `true`.
        lines += [f"{option.lstrip('-')} = {'true' if value is None else value}" for option, value in own]
    return "\n".join(lines) + "\n"


HELP_CACHE = {}


def server_help(exe):
    """Return the help text of this llama-server (lowercase), kept in memory.

    It is used to pass only the options the server knows: they change from one version to the next, and an unknown
    option would stop it from starting.
    """
    key = str(exe)
    if key not in HELP_CACHE:
        try:
            result = subprocess.run([key, "--help"], capture_output=True, timeout=20, cwd=str(Path(key).parent))
            HELP_CACHE[key] = (result.stdout + result.stderr).decode("utf-8", "replace").lower()
        except (OSError, subprocess.SubprocessError):
            HELP_CACHE[key] = ""
    return HELP_CACHE[key]


def ram_cache_mb(profil):
    """Return the RAM (in MiB) llama-server may keep for its conversation cache (`--cache-ram`).

    Recent versions take up to 8 GB by default, IN ADDITION to the model: on a machine where the model sits in the
    graphics card, the RAM filled up anyway as messages went by ("loaded twice"). Lutin caps it at 5 % of the RAM, 2 GB
    at most, and turns it off (0) below 12 GB; the cache of the current slot stays (it goes with the model).
    """
    ram = float(getattr(profil, "ram_go", 0) or 0)
    if ram < 12:
        return 0
    return int(min(2048, ram * 1024 * 0.05))


def without_projector(aide):
    """Return the arguments that load the model without mapping its file into memory, in the server's own words.

    That is `--no-mmap` up to llama.cpp 0.x, and `--load-mode none` since these options were merged into `--load-mode`
    (llama.cpp 1.0, `--no-mmap` removed). [] if the server knows neither.
    """
    if "--no-mmap" in aide:
        return ["--no-mmap"]
    if "--load-mode" in aide:
        return ["--load-mode", "none"]
    return []


def compressed_cache(aide, variante):
    """Return the arguments for an 8-bit conversation cache (`-ctk q8_0 -ctv q8_0`).

    Lutin asks the same of Ollama (OLLAMA_KV_CACHE_TYPE) and TabbyAPI (cache_mode Q8): half the memory for the same
    window. Without it, llama.cpp reserved 9.4 GB of cache for a 32B at 36,864 tokens, Ollama 4.7. A compressed value
    cache requires "flash" attention: asked for with it, and only on a card where it is safe (CUDA, Metal). [] if the
    server does not know these options.
    """
    if variante not in ("cuda", "metal") or not all(
        option in aide for option in ("--cache-type-k", "--cache-type-v", "--flash-attn")
    ):
        return []
    return (["-fa", "on"] if "[on|off|auto]" in aide else ["-fa"]) + ["-ctk", "q8_0", "-ctv", "q8_0"]


CACHE_KINDS = ("f16", "q8_0", "q4_0")  # what a person may choose for the conversation cache
ATTENTION = ("on", "off")


def cache_arguments(aide, variante, kind="", attention=""):
    """The arguments of the conversation cache: its type and « flash » attention, as the person chose them ("" for
    automatic, `compressed_cache`). A compressed cache needs flash attention: asked for with it. What this llama-server
    does not know is left out."""
    if not kind and not attention:
        return compressed_cache(aide, variante)
    if not kind and attention == "on":
        kind = "q8_0" if compressed_cache(aide, variante) else ""
    known = "--cache-type-k" in aide and "--cache-type-v" in aide
    options = []
    if "--flash-attn" in aide:
        wanted = attention or ("on" if kind not in ("", "f16") else "")
        if "[on|off|auto]" in aide:
            options = ["-fa", wanted] if wanted else []
        elif wanted == "on":
            options = ["-fa"]  # before it took a value: off unless asked
    return options + (["-ctk", kind, "-ctv", kind] if kind and known else [])


def preset_cache(arguments):
    """`cache_arguments` as [(name, value)] of the router's file."""
    names = {"-fa": "flash-attn", "-ctk": "cache-type-k", "-ctv": "cache-type-v"}
    out = []
    for place, word in enumerate(arguments):
        if word in names:
            value = arguments[place + 1] if place + 1 < len(arguments) else ""
            out.append((names[word], "on" if not value or value.startswith("-") else value))
    return out


def adapters(aide, items):
    """The arguments that load these adapters ([{"fichier", "force"}]). Their strength is given once the server is ready
    (`LlamaCppEngine._set_strengths`): `--lora-scaled` cuts « C:/x.gguf:0.5 » at each colon and refuses the path of a
    Windows disk."""
    if not items or "--lora" not in aide:
        return []
    paths = [str(item["fichier"]) for item in items]
    listed = aide.partition("--lora ")[2][:300].partition("--lora-scaled")[0]
    if "comma-separated" in listed:
        return ["--lora", ",".join(paths)]
    return [word for path in paths for word in ("--lora", path)]


def preset_adapters(items, folder):
    """The adapters as [(name, value)] of a model of the router's file, None when they cannot be written there: the
    strength is a part of the option, and a Windows path on another disk than llama.cpp's (`folder`) holds a colon."""
    if not items:
        return []
    if all(item["force"] == 1 for item in items):
        return [("lora", ",".join(str(item["fichier"]).replace("\\", "/") for item in items))]
    said = []
    for item in items:
        path = str(item["fichier"])
        if ":" in path:
            try:
                path = os.path.relpath(path, folder)
            except ValueError:  # another disk
                return None
        if ":" in path:
            return None
        said.append("{}:{}".format(path.replace("\\", "/"), item["force"]))
    return [("lora-scaled", ",".join(said))]


def draft_names(aide):
    """The options of the draft model as this llama-server names them: (file, layers on the card, words at once), None
    when it takes none. The old names are still in the help of a recent one, as removed."""
    if "--spec-draft-model" in aide:
        return "--spec-draft-model", "--spec-draft-ngl", "--spec-draft-n-max"
    if "--model-draft" in aide and "--draft-max" in aide:
        return "--model-draft", "--gpu-layers-draft", "--draft-max"
    return None


NGRAM_TYPE = "ngram-cache"  # the value measured (tools/llamacpp_measure.py, 2026-12-09); the others were not


def ngram_speculation(aide):
    """The arguments of the n-gram speculation (`--spec-type ngram-cache`): the model's next words guessed from what is
    already in the conversation, then checked by the model itself, so the text stays the same. Measured on a real
    machine: 1.68 times faster on an answer that repeats what it read, 1.1 times on an ordinary one. [] when this
    llama-server does not list that value for `--spec-type`."""
    return ["--spec-type", NGRAM_TYPE] if lists_type(aide, NGRAM_TYPE) else []


DRAFT_TYPE = "draft-simple"  # another, smaller model guesses the next words
MTP_TYPE = "draft-mtp"  # the layers of the model trained to guess the next words, when its file holds them


def lists_type(aide, wanted):
    """True when this llama-server lists this value for `--spec-type`."""
    for line in str(aide).splitlines():
        if "--spec-type" in line:
            words = line.replace("|", " ").replace(",", " ").split()
            return wanted in {w.strip("[]{}(),'\"") for w in words}
    return False


def with_measured(command, options, aide, draft=None, draft_layers=None):
    """Return `command` with the options measured for its model (`llamacpp_sweep`) in place of the usual ones; the ones
    this llama-server does not know are left out. `draft`: the file of the draft model that goes with them, and
    `draft_layers` how many of its layers go on the card (None: the choice of llama.cpp)."""
    chosen = {}
    if options.get("ubatch") and "--ubatch-size" in aide:
        chosen["--ubatch-size"] = str(options["ubatch"])
    if options.get("partage") and "--moe-cache-cpu-share" in aide:
        chosen["--moe-cache-cpu-share"] = str(options["partage"])
    if options.get("mtp") and lists_type(aide, MTP_TYPE):
        chosen["--spec-type"] = MTP_TYPE
    names = draft_names(aide) if draft else None
    if names:
        chosen[names[0]] = str(draft)
        if draft_layers is not None and names[1] in aide:
            chosen[names[1]] = str(draft_layers)
        if options.get("brouillon_max") and names[2] in aide:
            chosen[names[2]] = str(options["brouillon_max"])
        # Always said, or taken away: guessing from the conversation is another way, the two are not measured together.
        chosen["--spec-type"] = DRAFT_TYPE if lists_type(aide, DRAFT_TYPE) else None
    kept, skip = [], False
    for word in command:
        if skip:
            skip = False
        elif word in chosen:
            skip = True
        else:
            kept.append(word)
    return kept + [word for name, value in chosen.items() if value is not None for word in (name, value)]


def places(aide, count, ctx):
    """Return the options for `count` conversations of `ctx` tokens at the same time, over one copy of the weights.

    One reserve shared by all when this llama-server knows it, with a place more for the conversation of the person (an
    idle place costs nothing there); else as many equal parts."""
    if "--kv-unified" not in aide:
        return ["--parallel", str(count)]
    options = ["--parallel", str(count + 1), "--kv-unified"]
    return [*options, "--kv-unified-per-slot", str(ctx)] if "--kv-unified-per-slot" in aide else options


# The starts tried one after the other for a model the memory refused, each asking for less (`LlamaCppEngine._launch`).
AS_PLANNED, CAREFUL, LIGHT, NO_CARD = range(4)
CAREFUL_MARGIN = 1536 << 20  # what a careful start leaves free on the card besides


def cautious(aide, step, layers=0, mixture=False, plan=None):
    """Return the options of a start that asks for little: [(option, value)]. The file stays mapped, so the weights outside
    the card are read from the disk as they are needed. Only options every llama-server has known for long.

    LIGHT: of a mixture of experts, all but its experts on the card; of another model, a bit more than half of what the
    plan put there. NO_CARD: the processor alone, slow but it starts."""
    fixed = [("--fit", "off")] if "--fit" in aide else []  # the layers are given: nothing to look for
    if step >= NO_CARD:
        return [*fixed, *([("--device", "none")] if "--device" in aide else []), ("-ngl", "0")]
    share = plan["layers_on_card"] if plan and "layers_on_card" in plan else 1.0
    if mixture and share >= 1.0 and "--n-cpu-moe" in aide:
        return [*fixed, ("-ngl", "99"), ("--n-cpu-moe", str(layers or 999))]
    if not layers:
        return [("--fit", "on")] if fixed else [("-ngl", "0")]
    return [*fixed, ("-ngl", str(int(layers * share * (0.3 if mixture else 0.6))))]


def planned(aide, plan, margin, step=AS_PLANNED):
    """Return the options that put a model where the planner said (`lutin.placement`, ADR 0056): [(option, value)], the
    value None for a flag. [] when there is nothing to arbitrate (the whole model is at ease on the card) or when this
    llama-server does not know `--fit-target`: the start is then the usual one.

    llama.cpp measures the free memory itself just before it loads, more exactly than any estimate. It is told what the
    plan decided: the room to leave on the card (`margin`, bytes), the length of conversation that must not be
    shortened, and where the rest goes. `step`: more careful after a start the memory refused."""
    if plan is None or "--fit-target" not in aide:
        return []
    if step == AS_PLANNED and plan["whole_on_card"] and plan["level"] == "great":
        return []
    mapped = step > AS_PLANNED or plan.get("mapped", False)
    margin += CAREFUL_MARGIN if step > AS_PLANNED else 0
    options = [("--fit", "on"), ("--fit-target", str(max(1, margin >> 20)))]
    if "--fit-ctx" in aide:
        # the length of one conversation: llama-server multiplies it by its number of places itself
        options.append(("--fit-ctx", str(int(plan["context"]))))
    disk = plan["disk"]
    if disk["lazy"] and "--lazy-mode" in aide:
        options.append(("--lazy-mode", "on"))
    cached = plan["ram"]["experts"] and plan["vram"]["overhead"] and plan.get("expert_cache")
    if cached and step == AS_PLANNED and "--moe-cache-fit" in aide:
        # The experts wait in the memory, the ones asked most often are kept on the card. llama.cpp then chooses how
        # the file is read too, from the free memory alone: told when what Windows can promise is what is short.
        # « auto » and not « mmap »: both leave the experts in their file, but with « auto » the card takes them from a
        # memory locked in place, at the full speed of the link; asked for « mmap », it is refused that (docs/moe-cache.md
        # of llama.cpp), and a large model answered about twice slower.
        options.append(("--moe-cache-fit", None))
        if mapped and "--load-mode" in aide:
            options.append(("--load-mode", "auto" if automatic_loading(aide) else "mmap"))
    elif not disk["experts"] and not disk["lazy"] and not mapped:
        # Nothing stays on the disk: the file is not mapped, or its pages would fill the memory a second time.
        loaded = without_projector(aide)
        options += [(loaded[0], loaded[1] if len(loaded) > 1 else None)] if loaded else []
    return options


def automatic_loading(aide):
    """True when this llama-server has a loading mode it chooses itself (`--load-mode auto`)."""
    return "- auto" in aide.partition("--load-mode ")[2][:400]


# Where the cache of experts looks for them: on the card itself, or from the processor. On Windows with an NVIDIA card, a
# Qwen 4 answered differently with the first (llama.cpp #34508: one word in twenty, broken code), and it is the faster of
# the two by a fifth. Until it is settled there, the sure one, unless the person chose the other (`recherche_experts`).
SEARCH_ON_CARD = "LLAMA_MOE_CACHE_IN_GRAPH"
EXPERT_SEARCH = ("safe", "fast")


def careful_cache(options, architecture, windows, environment, choice="safe"):
    """The variables added to the start of a model whose cached experts may answer wrongly: {} for all the others, and
    when the person set it themselves or chose the fast way."""
    concerned = (
        choice != "fast"
        and windows
        and ("--moe-cache-fit", None) in options
        and str(architecture or "").startswith("qwen4")
    )
    return {SEARCH_ON_CARD: "0"} if concerned and SEARCH_ON_CARD not in environment else {}


def spare_threads(machine, processors):
    """`machine` (the machine settings) with two processors left free when the experts are cached on the card: the search
    of the cache then runs on the card itself, instead of going back to the processor at each layer."""
    if "--threads" not in machine or not processors or processors < 4:
        return machine
    at = machine.index("--threads") + 1
    return [*machine[:at], str(min(int(machine[at]), processors - 2)), *machine[at + 1 :]]


def without_fit(machine):
    """Return `machine` (the machine settings) without `--fit on`."""
    kept, i = [], 0
    while i < len(machine):
        if machine[i] == "--fit":
            i += 2
            continue
        kept.append(machine[i])
        i += 1
    return kept


def machine_settings(aide, variante, taille_go, profil):
    """Return what llama.cpp can tune and Lutin tunes from the machine: (arguments, fitted).

    - the number of compute threads = the physical cores (llama.cpp sometimes takes too many, which slows it down);
    - the conversation cache in RAM, capped (see `ram_cache_mb`);
    - on a graphics card, a model that does not fit entirely (Lutin's judgement, as for Ollama): `--fit` lets llama.cpp
      split the layers between the card and the processor, instead of forcing everything onto the card.

    `fitted` is True in this second case: the caller then does not force all layers onto the card. Without a machine
    profile or without the option in the help, nothing is added.
    """
    arguments, fitted = [], False
    if profil is None:
        return arguments, fitted
    if getattr(profil, "coeurs", 0) and "--threads" in aide:
        arguments += ["--threads", str(int(profil.coeurs))]
    if "--cache-ram" in aide:
        arguments += ["--cache-ram", str(ram_cache_mb(profil))]
    if variante in ("cuda", "vulkan", "metal") and taille_go and "--fit" in aide:
        from .. import model_fit

        if model_fit.judge({"go": taille_go}, profil).get("niveau") in ("limite", "trop_gros"):
            arguments += ["--fit", "on"]
            fitted = True
    return arguments, fitted


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, HELP_CACHE)
