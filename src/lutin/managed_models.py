"""The models of the three servers Lutin manages behind its OpenAI-compatible engine: ExLlamaV3, LM Studio and Colibri.

They have the same pages: the models on disk, a catalogue to explore (Hugging Face for the first two, Colibri's own
list), the quantisations of one repository, a check (newer versions of what ExLlamaV3 downloaded, or new models that
fit this machine) and a download. Each answer is judged for THIS machine (lutin.model_fit; Colibri judges for itself).
Shared by the old page (lutin.server) and /api/v1: one code for both.

The answers keep the shape of the old page (French keys); /api/v1 translates them. Every function raises NotChosen when
that server is not the one in use, and ValueError (a message for the person) when the catalogue cannot be read.
"""

import concurrent.futures
from pathlib import Path

from . import engines as _engines
from . import exllamav3_catalog as _exl_cat
from . import lmstudio_catalog as _lms_cat
from . import model_fit as _fit
from . import model_trust
from .i18n import t as _t

KINDS = ("exllamav3", "lmstudio", "colibri")
NAMES = {"exllamav3": "ExLlamaV3", "lmstudio": "LM Studio", "colibri": "Colibri"}


class NotChosen(ValueError):
    """The server asked for is not the one Lutin uses now."""


def engine(kind):
    """The engine of that server (ADR 0020: each one is an engine of its own)."""
    return _engines.ENGINES.get(kind) if kind in KINDS else None


def chosen(kind):
    """Is `kind` the engine in use? False for an unknown kind."""
    from . import agent as _agent

    return kind in KINDS and _agent.local_engine().id == kind


def _require(kind):
    server = engine(kind)
    if server is None or not chosen(kind):
        raise NotChosen(_t("{} n'est pas le serveur choisi.").format(NAMES.get(kind, kind)))
    return server


def _judge(kind=""):
    """The verdict for a size in GB on this machine.

    ExLlamaV3 runs on the graphics card alone and reserves the cache of the conversation window at once: its verdict
    counts that (model_fit.judge_card_only), the others' the common way.
    """
    profile = _fit.ready_profile()
    if profile is None:
        return lambda gb, kv=None, name="", entry=None: None
    if kind == "exllamav3":
        ctx = _context_size()
        return lambda gb, kv=None, name="", entry=None: _fit.judge_card_only(gb, profile, ctx, kv)
    from . import fit_assistant

    server = engine(kind)
    # LM Studio and Colibri both keep experts in the memory; Colibri also reads the ones that do not fit from the disk.
    can = {"experts_in_ram": True, "from_disk": kind == "colibri"}
    return lambda gb, kv=None, name="", entry=None: fit_assistant.verdict(
        server, gb * 1e9, entry or ({"kv_mo_1k": kv} if kv else None), name, profile=profile, **can
    )


def judge(kind):
    """The verdict function of a server, for the model sources.

    It takes a size in GB (and the model's cache in MB per 1,000 tokens when known) and returns {niveau, texte}.
    """
    return _judge(kind)


# A search waits this long at most for the config.json of its models; those not read by then keep the cautious estimate.
KV_BUDGET_S = 4.0


def _kv_of_repo(repo, revisions=(), base=""):
    """The cache of a repository's model, or None if no source says.

    Read from the config.json of one of its quantisations, of its main branch, or of the model it was made from.
    """
    sources = [(repo, r) for r in revisions[:1]] + [(repo, "main")] + ([(base, "main")] if base else [])
    for source_repo, revision in sources:
        kv = _exl_cat.kv_of(source_repo, revision)
        if kv:
            return kv
    return None


def _beyond_size(kind, server, name, found=()):
    """What the judge is told of a model besides its size, for LM Studio, which keeps experts in the memory: its name,
    and what the start of one of its files says (`expert_share`) when its precisions were `found`."""
    if kind != "lmstudio":
        return {}
    from . import expert_share

    files = [item["premier"] for item in found if item.get("premier")]
    return {"name": name, "entry": expert_share.lightest(server, name, files) if files else None}


def _kv_of_found(found):
    """{repository: cache} for the models of a search, read in parallel within KV_BUDGET_S."""
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=6)
    jobs = {pool.submit(_kv_of_repo, m["id"], (), m.get("base", "")): m["id"] for m in found}
    done, _ = concurrent.futures.wait(jobs, timeout=KV_BUDGET_S)
    pool.shutdown(wait=False, cancel_futures=True)
    return {jobs[job]: job.result() for job in done if not job.exception()}


def _context_size():
    """The conversation window Lutin asks TabbyAPI to reserve (the settings' num_ctx)."""
    try:
        from . import core as _m

        return int(_m.settings().get("num_ctx") or 0) or 16384
    except Exception:  # noqa: BLE001  (unreadable settings: the default of the settings)
        return 16384


def _on_disk(kind, server):
    """(models on disk, server present, models folder, catalogue search, quantisations) for `kind`."""
    if kind == "exllamav3":
        from . import exllamav3 as _exl

        return (
            _exl.list_models(server._folders()),
            server._exllamav3() is not None,
            str(_exl.folder_models(server._folders())),
            _exl_cat.search,
            _exl_cat.quantizations,
        )
    if kind == "lmstudio":
        from . import lmstudio as _lmstudio

        present = server._lmstudio() is not None
        return (
            (_lmstudio.models() if present else []),
            present,
            str(_lmstudio.models_folder()),
            _lms_cat.search,
            _lms_cat.quantizations,
        )
    from . import colibri as _colibri

    present = _colibri.installed(server._folders()) is not None
    return (
        (_colibri.installed_models(server._folders(), server.colibri_model()) if present else []),
        present,
        str(_colibri.folder_models(server._folders())),
        None,
        None,
    )


def models(kind, current_model):
    """The models on disk, each judged here and marked when in use, with the state of the server and how to start it."""
    server = _require(kind)
    installed, present, folder, _, _ = _on_disk(kind, server)
    judge = _judge(kind)

    def kv(entry):
        if kind != "exllamav3":
            return None
        from . import kv_cache

        return kv_cache.of_folder(Path(folder) / entry["nom"])

    return {
        "modeles": [
            dict(
                entry,
                adequation=judge(entry["taille_go"], kv(entry), **_beyond_size(kind, server, entry["nom"]))
                if entry.get("taille_go")
                else None,
                utilise=(entry["nom"] == current_model) if kind != "colibri" else True,
            )
            for entry in installed
        ],
        "installe": present,
        "dossier": folder,
        "actif": bool(server.models()["actif"]) if present else False,
        "maj": kind == "exllamav3",
        "nom": NAMES[kind],
        "statut": server.status().get("detail", "") if present else "",
        "demarrer": server.actions().get("demarrer") if present else None,
    }


def catalog(kind, words="", order="recent", community=False, page=1, uncensored=False):
    """{modeles, suite}: the catalogue, each model judged here and with the revisions already on disk. `uncensored`:
    only the models without refusals, of all the authors (the official ones publish none)."""
    server = _require(kind)
    installed, _, _, search, _ = _on_disk(kind, server)
    if kind == "colibri":
        found = colibri_catalog(server, installed, words)
        if uncensored:
            found = dict(found, modeles=[m for m in found["modeles"] if model_trust.uncensored(m["id"])])
        return found
    if uncensored:
        found = model_trust.search_uncensored(words, lambda term: search(term, order, True, page))
    else:
        found = search(words, order, community, page)
    judge, on_disk = _judge(kind), {}
    for entry in installed:
        on_disk.setdefault(entry.get("depot", "") or entry["nom"], []).append(entry.get("revision") or "main")
    caches = _kv_of_found([m for m in found["modeles"] if m.get("estimation_go")]) if kind == "exllamav3" else {}
    for m in found["modeles"]:
        m["adequation"] = (
            judge(m["estimation_go"], caches.get(m["id"]), **_beyond_size(kind, server, m["id"]))
            if m.get("estimation_go")
            else None
        )
        m["installes"] = on_disk.get(m["id"], [])
    return found


def colibri_catalog(server, installed, words):
    """Colibri's catalogue in the shape of the others.

    Judged by Colibri itself (« fits » / « does not fit »), filtered by the words searched.
    """
    from . import colibri as _colibri

    wanted = str(words or "").lower().split()
    out = []
    for m in sorted(_colibri.catalogue(server._folders()), key=lambda model: (not model["ok"], model["go"])):
        if wanted and not all(w in m["id"].lower() for w in wanted):
            continue
        verdict = (
            {"niveau": "bien", "texte": _t("Colibri juge que ce modèle tient sur cette machine.")}
            if m["ok"]
            else {"niveau": "trop_gros", "texte": m["raison"] or _t("Ne tient pas sur cette machine.")}
        )
        out.append(
            {
                "id": m["id"],
                "nom": m["id"],
                "auteur": "colibri",
                "telechargements": 0,
                "aime": 0,
                "maj": "",
                "capacites": [],
                "licence": "",
                "base": "",
                "estimation_go": m["go"],
                "adequation": verdict,
                "installes": ["prêt"] if any(m["id"] in entry["nom"] for entry in installed) else [],
                "direct": True,
            }
        )
    return {"modeles": out, "suite": False}


def quantizations(kind, repo):
    """The quantisations of one repository, each judged here and marked when already on disk.

    Colibri has none: it prepares a model by its id.
    """
    server = _require(kind)
    installed, _, _, _, quants = _on_disk(kind, server)
    if quants is None:
        raise ValueError(_t("Ce serveur n'a pas de quantifications à choisir."))
    judge = _judge(kind)
    on_disk = {entry.get("revision") or "main": entry["nom"] for entry in installed if entry.get("depot") == repo}
    found = quants(repo)
    kv = _kv_of_repo(repo, [item["revision"] for item in found]) if kind == "exllamav3" and found else None
    more = _beyond_size(kind, server, repo, found)
    for item in found:
        item["adequation"] = judge(item["go"], kv, **more) if item.get("go") else None
        item["installe"] = item["revision"] in on_disk
        item["nom_ici"] = on_disk.get(item["revision"], "")
    return found


# How many models the « recommended for this machine » list holds.
RECOMMENDED = 5
# How many of the most downloaded repositories are looked at (each costs a few requests for its exact sizes).
RECOMMENDED_CANDIDATES = 10
# The verdicts of lutin.model_fit that mean « runs well here ».
GOOD = ("ideal", "bien")


def recommended(kind, uncensored=False):
    """The models this machine runs well, one line each with the quantisation to take.

    Returns `[{id, nom, revision, go, adequation, installe, nom_ici}]` (`nom_ici`: its name on the engine once it is
    here), the largest first, at most `RECOMMENDED`.
    The rule, plainly: among the most downloaded repositories, keep those whose size judged here is not « too big »,
    read their real quantisations (exact sizes), take the heaviest quantisation that is judged « ideal » or « good »,
    and list the repositories by that size: of two models that run well, the larger is the more capable. Colibri
    judges for itself. Nothing is downloaded. ValueError (a message) when the catalogue cannot be read.
    """
    server = _require(kind)
    installed, _, _, search, quants = _on_disk(kind, server)
    if kind == "colibri":
        fitting = [
            m
            for m in colibri_catalog(server, installed, "")["modeles"]
            if m["adequation"]["niveau"] in GOOD
            and not m["installes"]
            and (not uncensored or model_trust.uncensored(m["id"]))
        ]
        return [
            {
                "id": m["id"],
                "nom": m["nom"],
                "revision": "",
                "go": m["estimation_go"],
                "adequation": m["adequation"],
                "installe": False,
            }
            for m in sorted(fitting, key=lambda model: -(model["estimation_go"] or 0))[:RECOMMENDED]
        ]
    judge = _judge(kind)
    candidates = []
    if uncensored:
        listed = model_trust.search_uncensored("", lambda term: search(term, "populaire", True, 1))
    else:
        listed = search("", "populaire", False, 1)
    for m in listed["modeles"][: RECOMMENDED_CANDIDATES * 2]:
        verdict = judge(m["estimation_go"], **_beyond_size(kind, server, m["id"])) if m.get("estimation_go") else None
        if verdict is not None and verdict["niveau"] != "trop_gros":
            candidates.append(m)
    candidates = sorted(candidates, key=lambda model: -model["estimation_go"])[:RECOMMENDED_CANDIDATES]
    on_disk = {(entry.get("depot", ""), entry.get("revision") or "main"): entry["nom"] for entry in installed}

    def best(m):
        try:
            found = [quant for quant in quants(m["id"]) if quant.get("go")]
        except ValueError:
            return None  # a repository that cannot be read is left out, the others still count
        kv = (
            _kv_of_repo(m["id"], [quant["revision"] for quant in found], m.get("base", ""))
            if kind == "exllamav3" and found
            else None
        )
        more = _beyond_size(kind, server, m["id"], found)
        fitting = [(quant, judge(quant["go"], kv, **more)) for quant in found]
        fitting = [(quant, verdict) for quant, verdict in fitting if verdict is not None and verdict["niveau"] in GOOD]
        if not fitting:
            return None
        quant, verdict = max(fitting, key=lambda pair: pair[0]["go"])
        return {
            "id": m["id"],
            "nom": m["nom"],
            "revision": quant["revision"],
            "go": quant["go"],
            "adequation": verdict,
            "installe": (m["id"], quant["revision"]) in on_disk,
            "nom_ici": on_disk.get((m["id"], quant["revision"]), ""),
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        best_ones = [item for item in pool.map(best, candidates) if item]
    return sorted(best_ones, key=lambda item: -item["go"])[:RECOMMENDED]


def check(kind, scope):
    """Check for news: `scope` « maj » gives the newer versions of what ExLlamaV3 downloaded.

    The answer is {plus_recentes, erreurs}; any other scope gives new models that fit this machine
    ({propositions}, at most 8).
    """
    server = _require(kind)
    if kind == "exllamav3":
        from . import exllamav3 as _exl

        installed = _exl.list_models(server._folders())
        if scope == "maj":
            return _exl_cat.newer_versions(installed)
        candidates = _exl_cat.search("", "recent", False, 1)["modeles"]
        known = {entry.get("depot") for entry in installed}
    elif kind == "lmstudio":
        from . import lmstudio as _lmstudio

        candidates = _lms_cat.search("", "recent", False, 1)["modeles"]
        known = {entry["nom"].split("/")[-1] for entry in (_lmstudio.models() if server._lmstudio() else [])}
    else:
        from . import colibri as _colibri

        installed = _colibri.installed_models(server._folders(), server.colibri_model())
        candidates, known = [m for m in colibri_catalog(server, installed, "")["modeles"] if not m["installes"]], set()
    judge, proposals = _judge(kind), []
    for m in candidates:
        verdict = (
            (judge(m["estimation_go"]) if m.get("estimation_go") else None)
            if kind == "exllamav3"
            else (m.get("adequation") or (judge(m["estimation_go"]) if m.get("estimation_go") else None))
        )
        if m["id"] in known or not verdict or verdict["niveau"] == "trop_gros":
            continue
        proposals.append(dict(m, adequation=verdict))
    return {"propositions": proposals[:8]}


def download(kind, repo, revision=""):
    """Starts the download as a task of the engine; GET of the engines follows it.

    ExLlamaV3 downloads a branch of a repository, LM Studio a repository and its quantisation, Colibri prepares a
    model by its id.
    """
    server = _require(kind)
    if kind == "exllamav3":
        repo, revision = str(repo)[:120], str(revision or "")[:41]
        return _engines.launch_task(server, "telecharger:" + repo + ("@" + revision if revision else ""))
    if kind == "lmstudio":
        name = str(repo) + ("@" + str(revision) if revision else "")
        return _engines.launch_task(server, "telecharger:" + name[:121])
    return _engines.launch_task(server, "preparer:" + str(repo)[:41])
