"""Browse Ollama's library: recent or popular models, without waiting for them to enter Lutin's catalogue.

Lutin's catalogue is an annotated selection (ratings, memory needed); it cannot know a model released yesterday. This
page reads the public list of ollama.com (name, description, capabilities, sizes) and lets the person install any model
in one click. There is no official interface to query, so the reading is tolerant: if the site changes, the list is
simply empty (with a message), never an error that breaks the page. Nothing is installed without the person's click.
"""

import html
import platform
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from . import model_trust, updates
from .i18n import t as _t
from . import app_context as _context

URL = "https://ollama.com/search"
ORDERS = ("newest", "popular")
# The "capability" filter of ollama.com (parameter c).
CATEGORIES = ("", "tools", "vision", "thinking", "embedding")
# Order of magnitude of a Q4_K_M model, context and margin included: "8b" is about 5 GB.
GB_PER_BILLION = 0.62
# "Light": at most 4 billion parameters.
LIGHT_B = 4
CACHE_DURATION = 15 * 60
CAPABILITIES = ("tools", "vision", "thinking", "embedding", "audio", "cloud")
RE_BLOCK = re.compile(r'<li\s[^>]*>\s*<a href="/library/([A-Za-z0-9._-]+)"(.*?)</a>\s*</li>', re.S)
# The models of the community (« owner/name »), listed only for the ones without refusals: the library has none.
RE_COMMUNITY = re.compile(r'<li\s[^>]*>\s*<a href="/([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)"(.*?)</a>\s*</li>', re.S)
RE_NOTHING = re.compile(r'data-result-count="0"')  # the site answers, and has no model for these words
# The next page is given to the page's own script only, by its number; the first one is what a browser gets.
NEXT_PAGE = {"HX-Request": "true"}
RE_SIZE = re.compile(r"^(\d+(?:\.\d+)?[bm]|e\d+b|\d+x\d+(?:\.\d+)?b)$", re.I)
# "1m" is not a one-million-parameter model (it is a context length): in millions, the real small models are 22m, 135m,
# 270m...
MIN_MILLIONS = 20
CACHE = {}


def for_mac(nom):
    """True for a model or variant made for Macs (MLX, Apple's chip): "-mlx" in the name.

    Outside a Mac, Ollama refuses to run them.
    """
    return bool(re.search(r"(^|[-_.:/])mlx([-_.:]|$)", str(nom or ""), re.I))


def compatible_with(nom):
    """False for a model that will not run on this machine (MLX models outside a Mac): it is not offered."""
    return platform.system() == "Darwin" or not for_mac(nom)


def text_of(fragment):
    """The plain text of an HTML fragment: tags dropped, entities decoded, whitespace collapsed."""
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment))).strip()


def parse(page, community=False):
    """The models of a results page: [{nom, description, capacites, tailles, maj, telechargements}].

    `community`: those people published under their own name, too. An unrecognisable page gives an empty list.
    """
    models = []
    found = RE_BLOCK.findall(page or "")
    if community:
        found += [(name, body) for name, body in RE_COMMUNITY.findall(page or "") if not name.startswith("library/")]
    for name, body in found:
        # "5m" means 5 minutes ago, not 5 million parameters.
        without_age = re.sub(r'<span[^>]*title="Updated[^>]*>.*?</span>', "", body, flags=re.S)
        labels = [text_of(s) for s in re.findall(r"<span[^>]*>(.*?)</span>", without_age, re.S)]
        labels = [label for label in labels if label]
        description = re.search(r"<p[^>]*>(.*?)</p>", body, re.S)
        updated = re.search(r'title="Updated ([^"]+)"', body)
        downloads = re.search(r'title="([\d,]+) downloads"', body)
        models.append(
            {
                "nom": name,
                "description": text_of(description.group(1))[:300] if description else "",
                "capacites": [label.lower() for label in labels if label.lower() in CAPABILITIES],
                "tailles": [
                    label.lower()
                    for label in labels
                    if RE_SIZE.match(label)
                    and not (label.lower().endswith("m") and 0 < billions(label) * 1000 < MIN_MILLIONS)
                ],
                "maj": html.unescape(updated.group(1)) if updated else "",
                "telechargements": int(downloads.group(1).replace(",", "")) if downloads else 0,
            }
        )
    return models


def billions(size):
    """The billions of parameters of a displayed size, or 0 when unknown.

    "8b" -> 8, "8x7b" -> 56, "e4b" -> 4, "270m" -> 0.27.
    """
    t = str(size or "").lower()
    m = re.match(r"^(\d+)x(\d+(?:\.\d+)?)b$", t)
    if m:
        return int(m.group(1)) * float(m.group(2))
    m = re.match(r"^e?(\d+(?:\.\d+)?)([bm])$", t)
    if not m:
        return 0
    return float(m.group(1)) * (1 if m.group(2) == "b" else 0.001)


def estimated_gb(size):
    """Estimated room in GB of a size (Q4, Ollama's default precision).

    An estimate, not a measurement: the label says so.
    """
    return round(max(billions(size) * GB_PER_BILLION, 0.3), 1) if billions(size) else 0


def evaluate_sizes(modeles, juger):
    """Add to each model `evaluations`: {size: {go, niveau, texte}}, from `juger(go) -> {niveau, texte}`.

    `juger` is this machine's judgement. The original list is left untouched (it is cached).
    """
    result = []
    for m in modeles:
        evaluations = {}
        for size in m["tailles"]:
            gb = (m.get("go") or {}).get(size) or estimated_gb(size)
            if gb:
                evaluations[size] = dict(juger(gb), go=gb)
        result.append(dict(m, evaluations=evaluations))
    return result


def _find_sizes(modeles, http):
    """Complete the models whose sizes are not in the list (« qwen4 »): the page of each one gives them, with the exact
    weight. Without that they could not be offered at all. A page that cannot be read leaves its model as it is."""
    from . import model_variants

    def complete(model):
        try:
            sizes = model_variants.sizes_of(model["nom"], http)
        except (OSError, ValueError):
            return
        model.update(tailles=list(sizes), go=sizes)

    if modeles:
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(complete, modeles))


def search(
    terme="", ordre="newest", page=1, http=updates.http_get, now=time.time, categorie="", leger=False, uncensored=False
):
    """{modeles, suite} for a search (empty = everything). `uncensored`: only the models without refusals, those of the
    community included.

    Raises OSError if the site does not answer (or in offline mode).
    """
    if ordre not in ORDERS:
        raise ValueError(_t("Tri inconnu."))
    if categorie not in CATEGORIES:
        raise ValueError(_t("Catégorie inconnue."))
    terme = re.sub(r"[^\w.:/ -]", "", str(terme or ""))[:60].strip()
    if terme:
        # By date, a word brings the copies of everyone first and none of the library: the first page would be empty.
        ordre = "popular"
    page = max(1, min(int(page or 1), 20))
    key = (terme, ordre, page, categorie, bool(leger), bool(uncensored))
    cached = CACHE.get(key)
    if cached and now() - cached[0] < CACHE_DURATION:
        return cached[1]
    address = (
        URL
        + "?"
        + urllib.parse.urlencode(
            dict({"q": terme, "o": ordre, "page": page}, **({"c": categorie} if categorie else {}))
        )
    )
    status, _, body = http(address, NEXT_PAGE) if page > 1 else http(address)
    if status != 200:
        raise OSError(_t("ollama.com a répondu {}.").format(status))
    page_html = body.decode("utf-8", "replace")
    found = parse(page_html, community=uncensored)
    seen = set()
    # A same page does not repeat a model.
    unique = [m for m in found if not (m["nom"] in seen or seen.add(m["nom"]))]
    # Neither embedding models (no conversation), nor models that exist only in the cloud.
    kept = [
        m
        for m in unique
        if compatible_with(m["nom"])
        and (not uncensored or model_trust.uncensored(m["nom"]))
        and (categorie == "embedding" or "embedding" not in m["capacites"])
        and not ("cloud" in m["capacites"] and not m["tailles"])
    ]
    _find_sizes([m for m in kept if not m["tailles"]], http)
    if leger:
        # At least one size that fits a modest machine.
        kept = [m for m in kept if any(0 < billions(t) <= LIGHT_B for t in m["tailles"])]
    for m in kept:
        m["lien"] = "https://ollama.com/" + ("" if "/" in m["nom"] else "library/") + m["nom"]
    result = {
        "modeles": kept,
        "suite": 'data-has-more="true"' in page_html or f"page={page + 1}" in page_html,
    }
    earlier = CACHE.get((terme, ordre, page - 1, categorie, bool(leger), bool(uncensored)))
    if earlier and [m["nom"] for m in earlier[1]["modeles"]] == [m["nom"] for m in kept]:
        # The site no longer turns its pages the way Lutin asks: better an end than the same models for ever.
        result = {"modeles": [], "suite": False}
    if not found and page == 1 and not RE_NOTHING.search(page_html):
        raise OSError(
            _t(
                "La liste d'ollama.com n'a pas pu être lue (le site a peut-être changé). Tu peux toujours installer un modèle par son nom."
            )
        )
    CACHE[key] = (now(), result)
    return result


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CACHE)
