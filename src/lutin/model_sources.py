"""The models of an engine, the same way for every engine (ADR 0020, stage 2).

Each engine has one *model source* with the same six operations: `installed`, `recommended`, `search`, `variants`,
`download`, `remove` (and `check`, the newer versions and the new models of the servers Lutin manages, asked on
demand). They answer with the same entry whatever the engine, so that one page can show them (stage 3) and one family
of routes can serve them (`/engines/{id}/models*`).
The code that knows how an engine finds and fetches its models stays where it was (`model_catalog` and the library of
ollama.com for Ollama, the search of Hugging Face in `llamacpp_engine`, `managed_models` for ExLlamaV3, LM Studio and
Colibri); a source only puts it behind one shape.

An entry: `{id, name, revision, size_gb, approximate, fit, installed, in_use, summary, download, has_variants,
incomplete, removable}`. `id` is the name to give to « Download » (an Ollama tag, a repository of Hugging Face, the id
of a model of Colibri); `revision` is the quantisation or the file to take with it, empty when there is none to choose;
`fit` is `{level, text}` for THIS machine; `download` is `{possible, reason}`: every entry either can be downloaded or
says why not (too big, offline, a format this engine cannot read), never a silent absence of the button. `incomplete`
is a download that stopped halfway; `removable` says whether Lutin may delete an installed model (not one it did not
put there, nor the models of a server reached by its address).

Every source raises `NotChosen` for what only the engine in use can do, `ValueError` with a message for the person when
its catalogue cannot be read or when it does not do what is asked.
"""

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from . import engines
from . import model_catalog
from . import model_fit
from . import model_trust
from . import offline
from .i18n import t as _t
from .managed_models import NotChosen  # one error for « not the engine in use », whoever raises it
from . import app_context as _context

FIT_LEVELS = {"ideal": "comfortable", "bien": "good", "limite": "tight", "trop_gros": "too_big"}
# The orders of a search, as the page names them -> as managed_models names them.
ORDERS = {
    "recent": "recent",
    "popular": "populaire",
}
# What a model can do, as the page names it -> as the catalogue does.
CAPABILITIES = {
    "tools": "outils",
    "vision": "vision",
    "thinking": "reflexion",
}
RECOMMENDED = 5


class Unsupported(ValueError):
    """What this engine does not do (its message says what to do instead)."""


def fit_view(fit):
    """The verdict of the judge (`{niveau, texte}`) in the shape of the entries (`{level, text}`), or None.

    With `placement`, where the model goes (`fit_assistant.compact`), unless the engine is judged another way."""
    if not fit:
        return None
    view = {"level": FIT_LEVELS.get(fit["niveau"], fit["niveau"]), "text": fit["texte"]}
    return dict(view, placement=fit["placement"]) if fit.get("placement") else view


def download_state(fit, can=None, installed=False):
    """`{possible, reason}`: a model can be downloaded.

    Unless it is already here, the engine cannot take it, the network is off, or it does not fit.
    """
    if installed:
        return {"possible": False, "reason": _t("Déjà installé.")}
    if can is not None and not can.get("possible"):
        return {"possible": False, "reason": can.get("raison") or _t("Ce moteur ne télécharge pas de modèle.")}
    if offline.is_active() or engines.CONTEXT["hors_ligne"]():
        return {"possible": False, "reason": _t("Mode hors ligne : aucun téléchargement.")}
    if fit and fit.get("niveau") == "trop_gros":
        # Predicted too slow and nothing else: the person may try anyway (ROADMAP_V3 §2.2 #10).
        insist = {"insist": True} if (fit.get("placement") or {}).get("insist") else {}
        return {"possible": False, "reason": fit["texte"], **insist}
    return {"possible": True, "reason": ""}


# The roles of the catalogue under their v1 names, and the rating from which a role is a strength of the model (as the
# old catalogue tab said them).
ROLES_V1 = {"polyvalent": "general", "rapide": "fast", "creatif": "creative", "code": "code", "vision": "images"}
STRONG = 7


def strengths_of(model):
    """The roles a model of the catalogue is good at, the best first: `["code", "general"]`.

    Empty for a model the catalogue does not rate.
    """
    notes = model.get("notes") or {}
    return [
        ROLES_V1.get(role, role)
        for role, note in sorted(notes.items(), key=lambda pair: (-pair[1], pair[0]))
        if note >= STRONG
    ]


def entry(
    ident,
    name=None,
    revision="",
    size_gb=None,
    approximate=False,
    fit=None,
    installed=False,
    in_use=False,
    summary="",
    can=None,
    has_variants=False,
    incomplete=False,
    removable=None,
    strengths=(),
    licence=None,
    installed_as=None,
):
    """One model, in the shape every source gives.

    `fit` is the verdict as the judge writes it (`{niveau, texte}`). An installed model is removable unless said.
    `strengths`: the roles it is good at, when the source rates them (the catalogue of Lutin), so that every card says
    it whatever the engine. `licence`: `{name, free, note}` of a model of the catalogue (`note`: one sentence when it is
    not a standard free licence), None when the source does not say it. `installed_as`: the name of an installed model on
    its engine when it is not `ident` (a repository, whose file gives its name to the model): what measures it, plans it
    or runs it wants that one.
    """
    return {
        "id": ident,
        "name": name or ident.split("/")[-1],
        "revision": revision or "",
        "size_gb": size_gb,
        "approximate": bool(approximate),
        "fit": fit_view(fit),
        "installed": bool(installed),
        "in_use": bool(in_use),
        "summary": summary or "",
        "download": download_state(fit, can, installed),
        "has_variants": bool(has_variants),
        "incomplete": bool(incomplete),
        "removable": bool(installed) if removable is None else bool(removable and installed),
        "strengths": list(strengths),
        "licence": licence,
        "installed_as": (installed_as or ident) if installed else "",
    }


def licence_of(model):
    """The licence of a model of the catalogue, as the cards show it; None when it does not say one."""
    if not model.get("licence"):
        return None
    return {
        "name": _t(model["licence"]),
        "free": model_catalog.is_free(model),
        "note": _t(model["licence_note"]) if model.get("licence_note") else "",
    }


def _judge(engine):
    """The verdict for a size in GB on this machine, as the engine runs models.

    ExLlamaV3 runs on the card alone, the others the common way.
    """
    profile = model_fit.ready_profile()
    if profile is None:
        return lambda gb, **more: None
    if engine.id == engines.EXLLAMAV3:
        from . import managed_models

        return managed_models.judge(engine.id)
    from . import fit_assistant

    return lambda gb, **more: fit_assistant.verdict(engine, gb * 1e9, profile=profile, **more) if gb else None


class ModelSource:
    """What every engine answers.

    A source that does not do an operation says so with a ValueError the person can read.
    """

    def __init__(self, engine):
        self.engine = engine

    def installed(self):
        """The models already on this engine, as entries."""
        raise NotImplementedError

    def recommended(self, uncensored=False):
        """The models recommended for this machine, as entries (none by default). `uncensored`: only those without
        refusals."""
        return []

    def search(self, words="", page=1, order="recent", community=False, capability="", uncensored=False):
        """`{models, more}` for a search.

        `order` (recent, popular) and `community` are read by the managed servers, `capability` (tools, vision,
        thinking) by Ollama and the catalogue. `uncensored`: only the models whose refusals were removed.
        """
        return {"models": [], "more": False}

    def variants(self, ref):
        """The variants (precisions, files) of the model `ref`, as entries."""
        raise ValueError(_t("Ce moteur n'a pas de précision à choisir pour ses modèles."))

    def check(self, scope):
        """`scope` « updates » or « new »: `{models, errors}`.

        Ollama and llama.cpp have the proposals of the daily check (POST /models/check) instead.
        """
        raise Unsupported(_t("Ce moteur ne cherche pas ici les mises à jour de ses modèles."))

    def download(self, ref, revision=""):
        """Start the download of the model `ref` (and its `revision`, when the engine has some)."""
        raise ValueError(_t("Ce moteur gère ses modèles lui-même : installe-les depuis le moteur."))

    def remove(self, name):
        """Delete the installed model `name`."""
        raise ValueError(_t("Ce moteur gère ses modèles lui-même."))

    def _in_use(self):
        from . import agent

        return agent.local_engine().id == self.engine.id

    def _require_in_use(self):
        if not self._in_use():
            raise NotChosen(_t("{} n'est pas le moteur choisi.").format(self.engine.name))


def _without_refusals(model):
    """A model of the catalogue whose refusals were removed, by its name or the name of its repository."""
    return model_trust.uncensored(model["id"] + " " + model.get("depot", ""))


class CatalogueSource(ModelSource):
    """Ollama and llama.cpp: the curated catalogue of Lutin (Ollama tags, which both can run), then the open library of
    the engine."""

    def _catalogue(self, installed, uncensored=False):
        from . import fit_assistant, model_compat

        profile = model_fit.ready_profile()
        for model in _m._CATALOGUE["modeles"]:
            if not _without_refusals(model) if uncensored else model.get("avance"):
                continue
            verdict = model_compat.evaluate(model, self.engine, installed)
            if model.get("hors_ollama") and not verdict["compatible"]:
                continue  # only on Hugging Face, where this engine takes nothing: it would be a card without a button
            yield model, verdict, fit_assistant.offer(self.engine, model, profile, installed)

    def _offered(self, model, offered, can=None):
        """The entry of a model of the catalogue, as this engine would take it (`fit_assistant.offer`)."""
        return entry(
            offered["id"],
            _t(model["nom"]),
            revision=offered["revision"],
            size_gb=offered["size_gb"],
            fit=offered["fit"],
            installed=offered["installed"],
            installed_as=offered["installed_as"],
            in_use=offered["installed"] and offered["installed_as"] == str(_m.settings().get("modele") or ""),
            summary=_t(model.get("phrase", "")),
            strengths=strengths_of(model),
            can=can or self.engine.downloadable(),
            has_variants=self.engine.id == engines.OLLAMA or bool(offered["revision"]),
            licence=licence_of(model),
        )

    def installed(self):
        state = self.engine.models()
        sizes, current = state.get("tailles") or {}, str(_m.settings().get("modele") or "")
        judge, known = _judge(self.engine), {model["id"]: model for model in _m._CATALOGUE["modeles"]}
        return [
            entry(
                name,
                name,
                size_gb=round(sizes[name] / 1e9, 1) if sizes.get(name) else None,
                fit=judge(sizes[name] / 1e9, entry=known.get(name), name=name, download=False, **self._beside(name))
                if sizes.get(name)
                else None,
                installed=True,
                in_use=name == current,
            )
            for name in state.get("installes", [])
        ]

    def _beside(self, name):
        """What is loaded with this model and counts in its memory, as options of the judge."""
        return {}

    def recommended(self, uncensored=False):
        from . import fit_assistant, model_compat

        profile = model_fit.ready_profile()
        if profile is None:
            return []
        installed = set(self.engine.models().get("installes", []))
        catalogue = _m._CATALOGUE
        if uncensored:
            only = [dict(model, avance=False) for model in catalogue["modeles"] if _without_refusals(model)]
            catalogue = dict(catalogue, modeles=only)
        chosen = model_compat.roles_for(profile, catalogue, self.engine, installed, True)
        seen, out = set(), []
        for role in ("polyvalent", "rapide", "creatif", "code", "vision"):
            choice = chosen.get(role)
            if choice and choice.id not in seen:
                seen.add(choice.id)
                offered = fit_assistant.offer(self.engine, choice.modele, profile, installed)
                out.append(self._offered(choice.modele, offered))
        if uncensored:
            # a few of them take every role: the others that run well here are shown too
            for model, verdict, offered in self._catalogue(installed, True):
                well = (offered["fit"] or {}).get("niveau") in ("ideal", "bien")
                if model["id"] not in seen and verdict["compatible"] and well:
                    out.append(self._offered(model, offered))
        return sorted(out, key=lambda item: -(item["size_gb"] or 0))[:RECOMMENDED]

    def search(self, words="", page=1, order="recent", community=False, capability="", uncensored=False):
        words = str(words or "").strip().lower()
        installed = set(self.engine.models().get("installes", []))
        found = []
        # The catalogue is one page: what Lutin knows and recommends, before the open library.
        if int(page) == 1:
            for model, verdict, offered in self._catalogue(installed, uncensored):
                if words and words not in (model["id"] + " " + model["nom"] + " " + model.get("phrase", "")).lower():
                    continue
                if capability and CAPABILITIES[capability] not in model.get("capacites", []):
                    continue
                can = (
                    {"possible": verdict["compatible"], "raison": " ".join(verdict["raisons"])}
                    if not verdict["compatible"]
                    else None
                )
                found.append(self._offered(model, offered, can))
        more = False
        is_offline = offline.is_active() or engines.CONTEXT["hors_ligne"]()
        # Offline: the catalogue only, nothing asked of ollama.com or Hugging Face.
        library = None if is_offline else self._library(words, page, installed, order, capability, uncensored)
        if library is not None:
            # A model of the catalogue is not given again by the library.
            listed = {model["id"] for model in found}
            found.extend(model for model in library["models"] if model["id"] not in listed)
            more = library["more"]
        return {"models": found, "more": more}

    def _library(self, words, page, installed, order, capability, uncensored=False):
        return None

    def remove(self, name):
        self._require_in_use()
        from . import agent

        agent.delete_model(name)

    def _tag_variants(self, ref):
        """The precisions of a model of ollama.com (« qwen3:8b »), which llama.cpp downloads too without Ollama."""
        from . import expert_share, fit_assistant, model_variants

        found = model_variants.list_variants(ref)
        judge, installed = _judge(self.engine), set(self.engine.models().get("installes", []))
        base = next((model for model in _m._CATALOGUE["modeles"] if model["id"] == ref), None)
        base = base or expert_share.of(self.engine, ref)
        found_entries = [
            dict(
                entry(
                    v["id"],
                    v["id"],
                    revision=v["precision"],
                    size_gb=v["go"],
                    fit=judge(v["go"], entry=base, name=ref, download=v["id"] not in installed),
                    installed=v["id"] in installed,
                    summary=model_variants.describe(v["precision"]),
                    can=self.engine.downloadable(),
                ),
                default=bool(v.get("defaut")),
            )
            for v in found["variantes"]
        ]
        return fit_assistant.advise(found_entries)


class OllamaSource(CatalogueSource):
    """Ollama: its tags, with the precision variants read from ollama.com."""

    def _library(self, words, page, installed, order, capability, uncensored=False):
        from . import expert_share, model_discovery

        def ask(term, **only):
            by = "popular" if order == "popular" else "newest"
            return model_discovery.search(term[:100], by, page, categorie=capability, **only)

        if uncensored:
            found = model_trust.search_uncensored(words, lambda term: ask(term, uncensored=True))
        else:
            found = ask(words)
        judge = _judge(self.engine)
        out = []
        for item in expert_share.judged(
            self.engine, found["modeles"], lambda gb, **more: judge(gb, **more) or {"niveau": "", "texte": ""}
        ):
            for size in item["tailles"]:
                tag = "{}:{}".format(item["nom"], size)
                gb = item["evaluations"][size]["go"] if size in item["evaluations"] else None
                out.append(
                    entry(
                        tag,
                        tag,
                        size_gb=gb,
                        approximate=size not in (item.get("go") or {}),
                        fit=item["evaluations"].get(size) if gb else None,
                        installed=tag in installed,
                        summary=item["description"],
                        can=self.engine.downloadable(),
                        has_variants=True,
                    )
                )
        return {"models": out, "more": bool(found["suite"])}

    def variants(self, ref):
        return self._tag_variants(ref)

    def download(self, ref, revision=""):
        self._require_in_use()
        from . import agent

        # A precision is a tag of its own (« qwen3:8b-q4_K_M »): `ref` already names it.
        return agent.install_model(ref)


class LlamaCppSource(CatalogueSource):
    """llama.cpp managed by Lutin: the catalogue, then a search of Hugging Face repositories with their GGUF files."""

    def installed(self):
        """Its entries also say `in_place` (a file used where another tool put it, which Lutin never deletes), `missing`
        (that file is away), the LoRA `adapters` [{name, strength, missing}] and the `draft` model."""
        from . import llamacpp_sweep

        added, adapters, kept = self.engine.added(), self.engine.adapters(), llamacpp_sweep.options_kept(self.engine)
        kept = {} if self.engine.is_external() else kept
        out = super().installed()
        here = {item["name"] for item in out}
        out += [entry(name, name, installed=True) for name in added if name not in here]
        for item in out:
            name = item["name"]
            own = self.engine._added_file(name) if name in added else None
            item.update(
                in_place=own is not None,
                missing=own is not None and own["taille"] is None,
                adapters=[
                    {"name": one["fichier"].stem, "strength": one["force"], "missing": not one["present"]}
                    for one in adapters.get(name, [])
                ],
                draft=llamacpp_sweep.clean(kept.get(name)).get("brouillon", ""),
            )
        return out

    def _beside(self, name):
        draft = self.engine.draft_bytes(name, int(_m.settings().get("num_ctx") or 8192))
        return {"draft": draft} if draft else {}

    def _library(self, words, page, installed, order, capability, uncensored=False):
        # Hugging Face is searched for words; without them the catalogue above is the list.
        if not (words or uncensored) or int(page) > 1:
            return None
        if uncensored:
            found = model_trust.search_uncensored(
                words, lambda term: {"modeles": self.engine.search_models(term), "suite": False}
            )["modeles"]
        else:
            found = self.engine.search_models(words)
        return {
            "models": [
                entry(
                    item["id"],
                    item["id"],
                    summary=_t("{} téléchargements").format(item.get("telechargements", 0)),
                    can=self.engine.downloadable(),
                    has_variants=True,
                )
                for item in found
            ],
            "more": False,
        }

    def variants(self, ref):
        from . import expert_share, fit_assistant

        if "/" not in ref:
            return self._tag_variants(ref)  # a model of the catalogue
        from .llamacpp_engine.model_files import installed_name

        judge, files = _judge(self.engine), self.engine.repo_files(ref)
        base = expert_share.lightest(self.engine, ref, [item["fichier"] for item in files])
        here = set(self.engine.models().get("installes", []))
        found = [
            entry(
                ref,
                ref,
                revision=item["fichier"],
                size_gb=round(item["taille"] / 1e9, 1) if item["taille"] else None,
                fit=judge(item["taille"] / 1e9, entry=base, name=ref) if item["taille"] else None,
                installed=installed_name(item["fichier"]) in here,
                installed_as=installed_name(item["fichier"]),
                can=self.engine.downloadable(),
            )
            for item in files
        ]
        return fit_assistant.advise(found)

    def download(self, ref, revision=""):
        self._require_in_use()
        # An Ollama tag of the catalogue, or a repository whose file must be chosen.
        if not revision or "/" not in ref:
            from . import agent

            if "/" in ref and ":" not in ref:
                raise ValueError(_t("Choisis une précision (un fichier) de ce dépôt."))
            return agent.install_model(ref)
        possible = self.engine.downloadable()
        if not possible["possible"]:
            raise ValueError(possible["raison"])
        return engines.launch_task(
            self.engine,
            # the model is named in the task: without it the bar said « downloading llama.cpp », as if it were the engine
            f"telecharger:{ref}@{revision}",
            lambda action, progress: self.engine.download_model(ref, revision, progress),
        )


class ManagedSource(ModelSource):
    """ExLlamaV3, LM Studio, Colibri: `managed_models`, which already judges and fetches for each of them."""

    def _managed(self):
        from . import managed_models

        if not managed_models.chosen(self.engine.id):
            raise NotChosen(_t("{} n'est pas le moteur choisi.").format(self.engine.name))
        return managed_models

    def installed(self):
        seen = self._managed().models(self.engine.id, _m.settings().get("modele"))
        return [
            entry(
                item.get("depot") or item["nom"],
                item["nom"],
                revision=item.get("revision") or "",
                size_gb=item.get("taille_go"),
                fit=item.get("adequation"),
                installed=True,
                in_use=bool(item.get("utilise")),
                incomplete=bool(item.get("incomplet")),
                removable=item.get("supprimable", True) is not False,
            )
            for item in seen["modeles"]
        ]

    def recommended(self, uncensored=False):
        return [
            entry(
                item["id"],
                item["nom"],
                revision=item["revision"],
                size_gb=item["go"],
                fit=item["adequation"],
                installed=item["installe"],
                installed_as=item.get("nom_ici"),
                can=self._can(),
            )
            for item in self._managed().recommended(self.engine.id, **({"uncensored": True} if uncensored else {}))
        ]

    def search(self, words="", page=1, order="recent", community=False, capability="", uncensored=False):
        only = {"uncensored": True} if uncensored else {}
        found = self._managed().catalog(
            self.engine.id, str(words or "")[:100], ORDERS[order], bool(community), page, **only
        )
        return {"models": [self._listed(item) for item in found["modeles"]], "more": bool(found.get("suite"))}

    def _listed(self, item):
        return entry(
            item["id"],
            item.get("nom"),
            size_gb=item.get("estimation_go"),
            approximate=True,
            fit=item.get("adequation"),
            installed=bool(item.get("installes")),
            can=self._can(),
            has_variants=not item.get("direct"),
        )

    def check(self, scope):
        """« updates »: the newer versions of what ExLlamaV3 downloaded; « new »: new models that fit this machine
        (at most 8). LookupError for another scope."""
        if scope not in ("updates", "new") or (scope == "updates" and self.engine.id != engines.EXLLAMAV3):
            raise LookupError(scope)
        found = self._managed().check(self.engine.id, "maj" if scope == "updates" else "nouveaux")
        if scope == "updates":
            return {
                "models": [
                    entry(item["depot"], item["nom"], revision=item.get("revision") or "", can=self._can())
                    for item in found.get("plus_recentes", [])
                ],
                "errors": [str(error) for error in found.get("erreurs", [])],
            }
        return {"models": [self._listed(item) for item in found.get("propositions", [])], "errors": []}

    def variants(self, ref):
        if self.engine.id == engines.COLIBRI:
            raise ValueError(_t("Ce serveur n'a pas de quantifications à choisir."))
        from . import fit_assistant

        found = [
            entry(
                ref,
                revision=q["revision"],
                size_gb=q.get("go"),
                fit=q.get("adequation"),
                installed=bool(q.get("installe")),
                installed_as=q.get("nom_ici"),
                can=self._can(),
            )
            for q in self._managed().quantizations(self.engine.id, ref)
        ]
        return fit_assistant.advise(found)

    def download(self, ref, revision=""):
        return self._managed().download(self.engine.id, ref, revision)

    def remove(self, name):
        if any(item["name"] == name and not item["removable"] for item in self.installed()):
            raise ValueError(_t("Lutin n'a pas mis ce modèle ici : il ne le supprime pas."))
        from . import agent

        agent.delete_model(name)

    def _can(self):
        return self.engine.downloadable() if self.engine.id == engines.COLIBRI else {"possible": True}


class ExternalSource(ModelSource):
    """A server reached by its address: its models are its own, Lutin shows them and downloads nothing."""

    def installed(self):
        state = self.engine.models()
        current = str(_m.settings().get("modele") or "")
        return [
            entry(name, name, installed=True, in_use=name == current, removable=False)
            for name in state.get("installes", [])
        ]


def source_of(engine):
    """The model source of this engine."""
    if engine.id == engines.OLLAMA:
        return OllamaSource(engine)
    if engine.id == engines.LLAMACPP:
        return LlamaCppSource(engine)
    if engine.id in engines.MANAGED_SERVERS:
        return ManagedSource(engine)
    return ExternalSource(engine)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CAPABILITIES, keep="a read-only table (the CAPABILITIES changed is agent.ollama's)")
