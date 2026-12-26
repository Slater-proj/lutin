"""The precision (quantisation) variants of an Ollama model: q4_K_M, q5_K_M, q8_0, fp16...

A model is stored with a greater or lesser precision for its "weights". The lower it is, the smaller and faster the
file, and the more the model loses finesse, especially small models (malformed tool calls, less accurate answers).
Ollama installs 4-bit (q4_K_M) by default; each model's page on ollama.com also lists the other precisions
("qwen3:8b-q8_0"). Here that list is read, with the size of each variant, so Lutin can say which one fits the machine
and which one is worth it. Nothing is installed without the person's click.
"""

import re
import time

from . import model_discovery, updates
from .i18n import t as _t
from . import app_context as _context

# A model of the official library; an author's models ("author/model") live at https://ollama.com/author/model/tags.
URL = "https://ollama.com/library/{}/tags"
CACHE_DURATION = 30 * 60
CACHE = {}
RE_BLOCK = re.compile(
    r'<a href="/(?:library/)?([A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)?):([A-Za-z0-9._-]+)" class="md:hidden[^"]*">(.*?)</a>',
    re.S,
)
RE_SIZE = re.compile(r"([0-9]+(?:[.][0-9]+)?)\s*(GB|MB)", re.I)
RE_PRECISION = re.compile(r"^(q[0-9](?:_[0-9A-Za-z]+)*|fp16|bf16|f16|fp32)$", re.I)
# An Ollama model with its size (official, or "author/model" like the models without a filter), no precision chosen yet.
# The size of a model of experts has a dash (qwen4:35b-a3b).
RE_ID = re.compile(r"^([a-z0-9._-]+(?:/[a-z0-9._-]+)?):([a-z0-9._-]+)$", re.I)


def describe(precision):
    """A sentence on what this precision changes (an order of magnitude, not a measurement on the person's machine)."""
    p = precision.lower()
    if p.startswith(("q2", "q3")):
        return _t(
            "Très compressé : petit et rapide, mais le modèle perd nettement en justesse. À éviter pour les outils."
        )
    if p.startswith("q4"):
        return _t(
            "Le défaut : environ 4 fois plus petit que l'original, rapide. Un peu moins précis, surtout pour les petits modèles."
        )
    if p.startswith("q5"):
        return _t("Compromis : un peu plus gros et un peu plus lent que le 4 bits, nettement plus fidèle.")
    if p.startswith("q6"):
        return _t("Très fidèle, environ 1,5 fois plus gros que le 4 bits.")
    if p.startswith("q8"):
        return _t(
            "Presque sans perte, environ 2 fois plus gros et plus lent que le 4 bits. Recommandé pour les appels d'outils d'un petit modèle si la mémoire le permet."
        )
    return _t("Précision d'origine : très gros, pour les machines avec beaucoup de mémoire.")


def parse(page, nom, etiquette):
    """{defaut: {go}, variantes: [{precision, id, go}]} read from a model's tags page.

    `etiquette` is the size ("8b"). An unrecognisable page gives an empty list.
    """
    default, variants = None, []
    for model, tag, body in RE_BLOCK.findall(page or ""):
        # Mac (MLX) variants are not offered elsewhere: Ollama refuses to run them.
        if model != nom or not model_discovery.compatible_with(tag):
            continue
        m = RE_SIZE.search(model_discovery.text_of(body))
        if not m:
            continue
        gb = round(float(m.group(1)) / (1000 if m.group(2).upper() == "MB" else 1), 2)
        if tag == etiquette:
            default = {"id": f"{nom}:{tag}", "go": gb}
        elif tag.startswith(etiquette + "-") and RE_PRECISION.match(tag[len(etiquette) + 1 :]):
            variants.append({"precision": tag[len(etiquette) + 1 :], "id": f"{nom}:{tag}", "go": gb})
    if default:
        for variant in variants:
            # The variant that "model:size" already installs.
            variant["defaut"] = abs(variant["go"] - default["go"]) <= max(0.15, 0.05 * default["go"])
    return {"defaut": default, "variantes": sorted(variants, key=lambda variant: variant["go"])}


def _page(name, http, now):
    cached = CACHE.get(name)
    if cached and now() - cached[0] < CACHE_DURATION:
        return cached[1]
    status, _, body = http(URL.format(name) if "/" not in name else f"https://ollama.com/{name}/tags")
    if status != 200:
        raise OSError(_t("ollama.com a répondu {}.").format(status))
    page = body.decode("utf-8", "replace")
    CACHE[name] = (now(), page)
    return page


# A tag that names a size and nothing else: 8b, e4b, 270m, 95b-a7b.
RE_SIZE_TAG = re.compile(r"^(?:e?\d+(?:\.\d+)?[bm]|\d+x\d+(?:\.\d+)?b)(?:-a\d+(?:\.\d+)?b)?$", re.I)


def sizes_of(name, http=updates.http_get, now=time.time):
    """{tag: GB} of the sizes of a model of the library, read on its page: "95b-a7b" -> 53.0. A model that only has
    `latest` gives that one. {} when the page gives nothing (a model that runs on Ollama's servers only)."""
    sizes, latest = {}, {}
    for model, tag, body in RE_BLOCK.findall(_page(name, http, now)):
        weight = RE_SIZE.search(model_discovery.text_of(body))
        if model != name or not weight or not model_discovery.compatible_with(tag):
            continue
        gb = round(float(weight.group(1)) / (1000 if weight.group(2).upper() == "MB" else 1), 2)
        if RE_SIZE_TAG.match(tag):
            sizes[tag.lower()] = gb
        elif tag == "latest":
            latest[tag] = gb
    return dict(sorted(sizes.items(), key=lambda pair: pair[1])) or latest


def list_variants(model, http=updates.http_get, now=time.time):
    """The precisions available for `modele` ("qwen3:8b").

    Raises ValueError if it is not a model of the official library, OSError if the site does not answer.
    """
    m = RE_ID.match(str(model or ""))
    if not m or RE_PRECISION.match(m.group(2)) or re.search(r"-(q[0-9]|f16|bf16|fp16|fp32)", m.group(2), re.I):
        raise ValueError(
            _t(
                "Les variantes de précision se choisissent à partir d'un modèle d'Ollama avec sa taille (par exemple qwen3:8b)."
            )
        )
    name, tag = m.group(1), m.group(2)
    result = parse(_page(name, http, now), name, tag)
    if not result["variantes"] and not result["defaut"]:
        raise OSError(_t("Les variantes de ce modèle n'ont pas pu être lues sur ollama.com."))
    return result


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CACHE)
