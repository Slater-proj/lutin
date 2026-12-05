"""The ExLlamaV3 models: where to find them, and how to judge them for this machine.

ExLlamaV3 reads models in the EXL3 format, published on Hugging Face. Its author (turboderp) publishes most of the
current models, one repository per model, with ONE BRANCH PER QUANTIZATION ("4.0bpw" = 4 bits per weight: small and
fast; "6.0bpw": more faithful, bigger). Other people publish them too. This module:
  - searches these repositories (recent or popular, official author or the whole community) with the public Hugging
    Face API, without an account;
  - lists the quantizations of a repository with their exact size (sum of the files of the branch);
  - estimates the size from the model name ("27B" at 4 bits is about 16 GB), to judge a repository without asking for
    all its branches;
  - tells whether a downloaded model has a newer version (the fingerprint of its branch has changed).
Everything goes through `http(url, headers) -> (status, headers, body)`: testable without a network. Nothing is
downloaded here."""

import concurrent.futures
import json
import re
import time
import urllib.parse

from . import kv_cache
from . import updates
from .i18n import t
from . import app_context as _context

API = "https://huggingface.co/api/models"
OFFICIAL_AUTHOR = "turboderp"
PER_PAGE = 24
RE_REPO = re.compile(r"^[A-Za-z0-9][\w.-]{0,60}/[A-Za-z0-9][\w.-]{0,100}$")
RE_BPW = re.compile(r"^(\d+(?:\.\d+)?)bpw")
RE_PARAMS = re.compile(r"(?<![\w.])(\d{1,4}(?:\.\d+)?)\s?[bB](?![a-zA-Z])")
# url -> (instant, value): neither the list nor the branches change within a few minutes
CACHE = {}
CACHE_DURATION = 300
# (repository, revision) -> conversation memory read from its config.json
KV = {}


def _json(url, http):
    """Reads a JSON document from Hugging Face, kept in CACHE for CACHE_DURATION seconds."""
    cached = CACHE.get(url)
    if cached and time.time() - cached[0] < CACHE_DURATION:
        return cached[1]
    try:
        status, _, body = http(url, {"Accept": "application/json"})
    except OSError as e:
        raise ValueError(t("Hugging Face ne répond pas ({}). Vérifie ta connexion.").format(str(e)[:80])) from e
    if status == 404:
        raise ValueError(t("Ce dépôt n'existe pas sur Hugging Face."))
    if status != 200:
        raise ValueError(
            t("Hugging Face a répondu une erreur (HTTP {}). Réessaie dans quelques minutes.").format(status)
        )
    try:
        value = json.loads(body.decode("utf-8"))
    except ValueError:
        raise ValueError(t("Réponse illisible de Hugging Face.")) from None
    CACHE[url] = (time.time(), value)
    return value


def estimate_gb(nom, bpw):
    """The likely size (GB) of a model from its name ("Qwen3-8B-exl3" at 4 bits is about 5.2 GB), or None when the
    name gives no number of parameters.

    A "mixture of experts" model (Qwen3-30B-A3B) weighs by its 30 billion, not its 3 active ones: the largest number
    of the name is taken."""
    numbers = [float(x) for x in RE_PARAMS.findall(str(nom))]
    if not numbers or not bpw:
        return None
    # plus the input and output layers, kept more precise (measured: 8B at 4 bits = 5.2 GB)
    return round(max(numbers) * float(bpw) / 8 * 1.1 + 0.8, 1)


def _capabilities(info):
    """The capabilities of a model read from its Hugging Face tags (only "vision" for now)."""
    tags = [str(tag) for tag in (info.get("tags") or [])]
    pipeline = str(info.get("pipeline_tag") or "")
    out = []
    if "image" in pipeline or any(tag in ("vision", "multimodal") for tag in tags):
        out.append("vision")
    return out


def search(
    q="",
    tri="recent",
    communaute=False,
    page=1,
    http=updates.http_get,
    auteur=OFFICIAL_AUTHOR,
    etiquette="exl3",
    bpw=4.0,
):
    """The matching EXL3 repositories: [{id, nom, telechargements, aime, maj, capacites, licence, base, estimation_go}]
    and `suite` (there are more).

    tri: "recent" or "populaire"; communaute: all authors instead of the official author only. One page of PER_PAGE;
    `page` widens the list (the API has no simple next page)."""
    page = max(1, min(int(page or 1), 10))
    # one more than asked: tells whether there is a next page
    limit = PER_PAGE * page + 1
    q = str(q or "").strip()[:60]
    params = [
        ("sort", "downloads" if tri == "populaire" else "lastModified"),
        ("direction", "-1"),
        ("limit", str(limit)),
    ]
    if communaute:
        params += [("filter", etiquette)] + ([("search", q)] if q else [])
    else:
        params += [("author", auteur), ("search", (q + " " + etiquette).strip())]
    params += [("expand[]", x) for x in ("downloads", "likes", "lastModified", "tags", "pipeline_tag")]
    data = _json(API + "?" + urllib.parse.urlencode(params), http)
    if not isinstance(data, list):
        raise ValueError(t("Réponse inattendue de Hugging Face."))
    out = []
    for m in data:
        ident = str(m.get("id", ""))
        if not RE_REPO.match(ident) or etiquette not in (
            ident.lower() + " " + " ".join(str(tag).lower() for tag in (m.get("tags") or []))
        ):
            continue
        if etiquette != "gguf" and (
            "gguf" in ident.lower() or "gguf" in [str(tag).lower() for tag in (m.get("tags") or [])]
        ):
            # a GGUF repository sometimes carries the "exl3" tag of its original model: ExLlamaV3 cannot read it,
            # so it has no quantization to offer
            continue
        tags = [str(tag) for tag in (m.get("tags") or [])]
        base = next((tag.split(":", 2)[2] for tag in tags if tag.startswith("base_model:quantized:")), "") or next(
            (tag.split(":", 1)[1] for tag in tags if tag.startswith("base_model:") and tag.count(":") == 1), ""
        )
        out.append(
            {
                "id": ident,
                "nom": ident.split("/")[-1],
                "auteur": ident.split("/")[0],
                "telechargements": int(m.get("downloads") or 0),
                "aime": int(m.get("likes") or 0),
                "maj": str(m.get("lastModified") or "")[:10],
                "capacites": _capabilities(m),
                "licence": next((tag.split(":", 1)[1] for tag in tags if tag.startswith("license:")), ""),
                "base": base,
                "estimation_go": estimate_gb(ident.split("/")[-1], bpw),
            }
        )
    return {"modeles": out[: PER_PAGE * page], "suite": len(out) > PER_PAGE * page}


def kv_of(depot, revision="main", http=updates.http_get):
    """The conversation memory of the model (MB per 1,000 tokens, at 16 bits) from the config.json of this revision
    of the repository, or None if Hugging Face does not give it (file missing, repository closed, no network).

    The verdict then keeps the cautious estimate. An architecture does not change: a figure read is kept for the
    session."""
    if not RE_REPO.match(str(depot or "")):
        return None
    key = (str(depot), str(revision or "main"))
    if key in KV:
        return KV[key]
    try:
        value = kv_cache.mb_per_1k(
            _json(
                "https://huggingface.co/"
                + urllib.parse.quote(key[0], safe="/")
                + "/resolve/"
                + urllib.parse.quote(key[1], safe="")
                + "/config.json",
                http,
            )
        )
    except ValueError:
        return None
    if value:
        KV[key] = value
    return value


def branches_of(depot, http=updates.http_get):
    """{branch name: fingerprint} of a repository."""
    if not RE_REPO.match(str(depot)):
        raise ValueError(t("Nom de dépôt invalide : écris « propriétaire/modèle » (Hugging Face)."))
    data = _json(API + "/" + urllib.parse.quote(depot, safe="/") + "/refs", http)
    return {str(b.get("name")): str(b.get("targetCommit", "")) for b in (data.get("branches") or []) if b.get("name")}


def commit_of(depot, revision, http=updates.http_get):
    """The current fingerprint of a revision (branch) of a repository, or '' if it does not exist."""
    return branches_of(depot, http).get(revision or "main", "")


def revision_size(depot, revision, http=updates.http_get):
    """Bytes of all the files of a revision (sum of the files of the branch): the total of a download.

    Raises ValueError if it cannot be read."""
    if not RE_REPO.match(str(depot)):
        raise ValueError(t("Nom de dépôt invalide : écris « propriétaire/modèle » (Hugging Face)."))
    data = _json(
        API
        + "/"
        + urllib.parse.quote(depot, safe="/")
        + "/tree/"
        + urllib.parse.quote(str(revision or "main"), safe=""),
        http,
    )
    return sum(int(item.get("size") or 0) for item in data if isinstance(item, dict) and item.get("type") == "file")


RE_BPW_IN_NAME = re.compile(r"(\d+(?:\.\d+)?)bpw", re.I)


def quantizations(depot, http=updates.http_get):
    """The quantizations of a repository: [{revision, bpw, go, commit}], sorted from the lightest to the heaviest.

    `go` = exact sum of the files of the branch (None if it cannot be read).

    A repository without a "4.0bpw"... branch that keeps its only quantization on "main" (.safetensors weights) offers
    it under "main", with `bpw` read from its name if it writes it. Before, the list was empty and the page had no
    button to download it."""
    found = []
    branches = branches_of(depot, http)
    for name, commit in branches.items():
        bpw_match = RE_BPW.match(name)
        if bpw_match:
            found.append({"revision": name, "bpw": float(bpw_match.group(1)), "commit": commit})
    if not found and "main" in branches:
        try:
            files = [
                str(item.get("path", "")).lower()
                for item in _json(API + "/" + urllib.parse.quote(depot, safe="/") + "/tree/main", http)
                if isinstance(item, dict) and item.get("type") == "file"
            ]
        except (ValueError, TypeError):
            files = []
        # a whole model, not a LoRA (adapter_config.json)
        if (
            "config.json" in files
            and any(f.endswith(".safetensors") for f in files)
            and not any(f.endswith(".gguf") for f in files)
        ):
            in_name = RE_BPW_IN_NAME.search(str(depot).split("/")[-1])
            found.append(
                {
                    "revision": "main",
                    "bpw": float(in_name.group(1)) if in_name else 0.0,
                    "commit": branches["main"],
                }
            )

    def size_of(entry):
        try:
            data = _json(
                API
                + "/"
                + urllib.parse.quote(depot, safe="/")
                + "/tree/"
                + urllib.parse.quote(entry["revision"], safe=""),
                http,
            )
            return (
                round(
                    sum(
                        int(item.get("size") or 0)
                        for item in data
                        if isinstance(item, dict) and item.get("type") == "file"
                    )
                    / 1e9,
                    1,
                )
                or None
            )
        except (ValueError, TypeError):
            return None

    if found:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            for entry, gb in zip(found, pool.map(size_of, found), strict=False):
                entry["go"] = gb
    return sorted(found, key=lambda entry: entry["bpw"])


def newer_versions(modeles, http=updates.http_get):
    """Among the models downloaded by Lutin ({nom, depot, revision, commit}), those whose branch has changed since:
    [{nom, depot, revision}].

    A model with no known origin cannot be checked."""
    newer, errors = [], []
    for model in modeles:
        if not model.get("depot") or not model.get("commit"):
            continue
        try:
            current = commit_of(model["depot"], model.get("revision") or "main", http)
        except ValueError as e:
            errors.append(str(e))
            continue
        if current and current != model["commit"]:
            newer.append({"nom": model["nom"], "depot": model["depot"], "revision": model.get("revision", "")})
    return {"plus_recentes": newer, "erreurs": sorted(set(errors))}


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CACHE, KV)
