"""The command line of llama-server.

The router's preset file, the options this llama-server knows (read from its help) and the options adapted to the
machine (threads, memory cache, --fit).
"""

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


NGRAM_TYPE = "ngram-cache"  # the value measured (tools/llamacpp_measure.py, 2026-12-09); the others were not


def ngram_speculation(aide):
    """The arguments of the n-gram speculation (`--spec-type ngram-cache`): the model's next words guessed from what is
    already in the conversation, then checked by the model itself, so the text stays the same. Measured on a real
    machine: 1.68 times faster on an answer that repeats what it read, 1.1 times on an ordinary one. [] when this
    llama-server does not list that value for `--spec-type`."""
    return ["--spec-type", NGRAM_TYPE] if lists_type(aide, NGRAM_TYPE) else []


MTP_TYPE = "draft-mtp"  # the layers of the model trained to guess the next words, when its file holds them


def lists_type(aide, wanted):
    """True when this llama-server lists this value for `--spec-type`."""
    for line in str(aide).splitlines():
        if "--spec-type" in line:
            words = line.replace("|", " ").replace(",", " ").split()
            return wanted in {w.strip("[]{}(),'\"") for w in words}
    return False


def with_measured(command, options, aide):
    """Return `command` with the options measured for its model (`llamacpp_sweep`) in place of the usual ones; the ones
    this llama-server does not know are left out."""
    chosen = {}
    if options.get("ubatch") and "--ubatch-size" in aide:
        chosen["--ubatch-size"] = str(options["ubatch"])
    if options.get("mtp") and lists_type(aide, MTP_TYPE):
        chosen["--spec-type"] = MTP_TYPE
    kept, skip = [], False
    for word in command:
        if skip:
            skip = False
        elif word in chosen:
            skip = True
        else:
            kept.append(word)
    return kept + [word for pair in chosen.items() for word in pair]


def places(aide, count, ctx):
    """Return the options for `count` conversations of `ctx` tokens at the same time, over one copy of the weights.

    One reserve shared by all when this llama-server knows it, with a place more for the conversation of the person (an
    idle place costs nothing there); else as many equal parts."""
    if "--kv-unified" not in aide:
        return ["--parallel", str(count)]
    options = ["--parallel", str(count + 1), "--kv-unified"]
    return [*options, "--kv-unified-per-slot", str(ctx)] if "--kv-unified-per-slot" in aide else options


def planned(aide, plan, margin):
    """Return the options that put a model where the planner said (`lutin.placement`, ADR 0056): [(option, value)], the
    value None for a flag. [] when there is nothing to arbitrate (the whole model is at ease on the card) or when this
    llama-server does not know `--fit-target`: the start is then the usual one.

    llama.cpp measures the free memory itself just before it loads, more exactly than any estimate. It is told what the
    plan decided: the room to leave on the card (`margin`, bytes), the length of conversation that must not be
    shortened, and where the rest goes."""
    if plan is None or "--fit-target" not in aide or (plan["whole_on_card"] and plan["level"] == "great"):
        return []
    options = [("--fit", "on"), ("--fit-target", str(max(1, margin >> 20)))]
    if "--fit-ctx" in aide:
        # the length of one conversation: llama-server multiplies it by its number of places itself
        options.append(("--fit-ctx", str(int(plan["context"]))))
    disk = plan["disk"]
    if disk["lazy"] and "--lazy-mode" in aide:
        options.append(("--lazy-mode", "on"))
    if plan["ram"]["experts"] and plan["vram"]["overhead"] and plan.get("expert_cache") and "--moe-cache-fit" in aide:
        # The experts wait in the memory, the ones asked most often are kept on the card. llama.cpp then chooses how
        # the file is read too.
        options.append(("--moe-cache-fit", None))
    elif not disk["experts"] and not disk["lazy"]:
        # Nothing stays on the disk: the file is not mapped, or its pages would fill the memory a second time.
        loaded = without_projector(aide)
        options += [(loaded[0], loaded[1] if len(loaded) > 1 else None)] if loaded else []
    return options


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
